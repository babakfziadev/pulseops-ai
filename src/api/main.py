from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from src.api.schemas import (
    AnalyticsQuestionRequest,
    AnalyticsQuestionResponse,
    BugTicketResponse,
    CSVIngestRequest,
    CSVIngestResponse,
    FeedbackCreateRequest,
    FeedbackIngestResponse,
    FeedbackResponse,
    TicketResponse,
)
from src.core.config import BASE_DIR, get_settings
from src.core.logger import get_logger
from src.db.postgres import BugTicket, Feedback, get_db, init_db
from src.db.qdrant_store import QdrantFeedbackStore
from src.pipelines.etl_pipeline import FeedbackETLPipeline, FeedbackInput
from src.services.analytics_qa import AnalyticsQAService
from src.services.analyzer_agent import BugAnalyzerAgent
from src.services.notifier import AlertNotifier

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    try:
        init_db()
    except Exception as exc:
        logger.warning("Database init skipped during startup: %s", exc)

    try:
        QdrantFeedbackStore().ensure_collection(vector_size=settings.embedding_dim)
    except Exception as exc:
        logger.warning("Qdrant collection check skipped during startup: %s", exc)

    yield


app = FastAPI(
    title="PulseOps-AI",
    description="Hybrid AI feedback triage, semantic deduplication, RAG root-cause analysis, and bug tracking API.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_etl_pipeline() -> FeedbackETLPipeline:
    return FeedbackETLPipeline()


def get_analyzer_agent() -> BugAnalyzerAgent:
    return BugAnalyzerAgent()


def get_analytics_service() -> AnalyticsQAService:
    return AnalyticsQAService()


def get_notifier() -> AlertNotifier:
    return AlertNotifier()


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "pulseops-ai"}


@app.post("/feedbacks", response_model=FeedbackIngestResponse, status_code=201)
def create_feedback(
    payload: FeedbackCreateRequest,
    db: Session = Depends(get_db),
    pipeline: FeedbackETLPipeline = Depends(get_etl_pipeline),
) -> FeedbackIngestResponse:
    try:
        item = FeedbackInput(
            text=payload.text,
            source=payload.source,
            rating=payload.rating,
            severity=payload.severity,
            sentiment=payload.sentiment,
            category=payload.category,
        )
        feedback, is_dup = pipeline.process_single(db=db, item=item)
        return FeedbackIngestResponse(
            feedback=FeedbackResponse.model_validate(feedback),
            is_duplicate=is_dup,
        )
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        db.rollback()
        logger.exception("Required resource missing while creating feedback: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Error creating feedback: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to process feedback: {exc}") from exc


@app.post("/feedbacks/ingest-csv", response_model=CSVIngestResponse)
def ingest_feedbacks_csv(
    request: CSVIngestRequest | None = None,
    db: Session = Depends(get_db),
    pipeline: FeedbackETLPipeline = Depends(get_etl_pipeline),
) -> CSVIngestResponse:
    settings = get_settings()
    raw_path = request.csv_path if request and request.csv_path else None
    if raw_path:
        candidate = Path(raw_path)
        csv_path = candidate if candidate.is_absolute() else (BASE_DIR / candidate)
    else:
        csv_path = settings.sample_feedbacks_path

    try:
        items = pipeline.extract_from_csv(csv_path=csv_path)
        report = pipeline.run_batch(db=db, items=items)
        return CSVIngestResponse(
            total_received=report.total_received,
            created_count=report.created_count,
            deduplicated_count=report.deduplicated_count,
            failed_count=report.failed_count,
            created_feedback_ids=report.created_feedback_ids,
            deduplicated_feedback_ids=report.deduplicated_feedback_ids,
        )
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        logger.exception("CSV file not found during ingestion: %s", exc)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("CSV ingestion failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"CSV ingestion failed: {exc}") from exc


@app.get("/feedbacks", response_model=list[FeedbackResponse])
def list_feedbacks(
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[FeedbackResponse]:
    try:
        query = db.query(Feedback)
        if severity:
            query = query.filter(Feedback.severity == severity)
        if category:
            query = query.filter(Feedback.category == category)
        rows = query.order_by(Feedback.id.desc()).limit(limit).all()
        return [FeedbackResponse.model_validate(row) for row in rows]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list feedbacks: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to list feedbacks: {exc}") from exc


@app.post("/feedbacks/{feedback_id}/analyze", response_model=BugTicketResponse)
def analyze_feedback(
    feedback_id: int,
    notify: bool = Query(default=True),
    db: Session = Depends(get_db),
    analyzer: BugAnalyzerAgent = Depends(get_analyzer_agent),
    notifier: AlertNotifier = Depends(get_notifier),
) -> BugTicketResponse:
    try:
        feedback = db.query(Feedback).filter(Feedback.id == feedback_id).first()
        if feedback is None:
            raise HTTPException(status_code=404, detail=f"Feedback {feedback_id} not found.")

        analysis = analyzer.analyze_and_create_ticket(db=db, feedback=feedback)
        ticket = db.query(BugTicket).filter(BugTicket.id == analysis.ticket_id).first()

        notif_sent = False
        notif_channel = "skipped"
        if notify and ticket is not None:
            notif_result = notifier.notify_ticket(db=db, ticket=ticket)
            notif_sent = notif_result.sent
            notif_channel = notif_result.channel

        return BugTicketResponse(
            ticket_id=analysis.ticket_id,
            feedback_id=analysis.feedback_id,
            title=analysis.title,
            root_cause=analysis.root_cause,
            suggested_fix=analysis.suggested_fix,
            used_llm=analysis.used_llm,
            notification_sent=notif_sent,
            notification_channel=notif_channel,
        )
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to analyze feedback %s: %s", feedback_id, exc)
        raise HTTPException(status_code=500, detail=f"Failed to analyze feedback: {exc}") from exc


@app.get("/tickets", response_model=list[TicketResponse])
def list_tickets(
    feedback_id: int | None = Query(default=None),
    notified: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[TicketResponse]:
    try:
        query = db.query(BugTicket)
        if feedback_id is not None:
            query = query.filter(BugTicket.feedback_id == feedback_id)
        if notified is not None:
            query = query.filter(BugTicket.notified == notified)
        rows = query.order_by(BugTicket.id.desc()).offset(offset).limit(limit).all()
        return [TicketResponse.model_validate(row) for row in rows]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list tickets: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to list tickets: {exc}") from exc


@app.get("/tickets/{ticket_id}", response_model=TicketResponse)
def get_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> TicketResponse:
    try:
        ticket = db.query(BugTicket).filter(BugTicket.id == ticket_id).first()
        if ticket is None:
            raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found.")
        return TicketResponse.model_validate(ticket)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to fetch ticket %s: %s", ticket_id, exc)
        raise HTTPException(status_code=500, detail=f"Failed to fetch ticket: {exc}") from exc


@app.post("/analytics/ask", response_model=AnalyticsQuestionResponse)
def ask_analytics(
    payload: AnalyticsQuestionRequest,
    db: Session = Depends(get_db),
    analytics_service: AnalyticsQAService = Depends(get_analytics_service),
) -> AnalyticsQuestionResponse:
    try:
        result = analytics_service.ask(db=db, question=payload.question)
        return AnalyticsQuestionResponse(
            question=str(result["question"]),
            answer=str(result["answer"]),
            used_llm=bool(result["used_llm"]),
            metrics=dict(result["metrics"]),
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Analytics query failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Analytics query failed: {exc}") from exc