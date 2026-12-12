from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.core.logger import get_logger
from src.db.postgres import BugTicket, Feedback
from src.services.llm_client import CloudLLMClient, LLMClientError

logger = get_logger(__name__)


class AnalyticsQAService:
    """Answers analytical questions over stored feedback and bug ticket metrics."""

    def __init__(self, llm_client: CloudLLMClient | None = None) -> None:
        self.llm_client = llm_client or CloudLLMClient()

    def build_metrics_summary(self, db: Session) -> dict[str, object]:
        total_feedbacks = int(db.query(func.count(Feedback.id)).scalar() or 0)
        total_duplicates_extra = int(
            db.query(func.coalesce(func.sum(Feedback.duplicate_count - 1), 0)).scalar()
            or 0
        )
        total_tickets = int(db.query(func.count(BugTicket.id)).scalar() or 0)

        severity_rows = (
            db.query(Feedback.severity, func.count(Feedback.id))
            .group_by(Feedback.severity)
            .all()
        )
        category_rows = (
            db.query(Feedback.category, func.count(Feedback.id))
            .group_by(Feedback.category)
            .all()
        )
        top_critical = (
            db.query(Feedback)
            .filter(Feedback.severity == "critical")
            .order_by(Feedback.duplicate_count.desc(), Feedback.id.desc())
            .limit(5)
            .all()
        )

        return {
            "unique_feedback_records": total_feedbacks,
            "merged_duplicate_reports": total_duplicates_extra,
            "total_bug_tickets": total_tickets,
            "by_severity": {str(k): int(v) for k, v in severity_rows},
            "by_category": {str(k): int(v) for k, v in category_rows},
            "top_critical_feedbacks": [
                {
                    "id": fb.id,
                    "category": fb.category,
                    "duplicate_count": fb.duplicate_count,
                    "text": fb.cleaned_text[:120],
                }
                for fb in top_critical
            ],
        }

    def ask(self, db: Session, question: str) -> dict[str, object]:
        metrics = self.build_metrics_summary(db)

        fallback_answer = (
            f"Summary: {metrics['unique_feedback_records']} unique feedback records "
            f"({metrics['merged_duplicate_reports']} merged duplicates) and "
            f"{metrics['total_bug_tickets']} bug tickets. "
            f"By severity: {metrics['by_severity']} | By category: {metrics['by_category']}."
        )

        answer_text = fallback_answer
        used_llm = False

        if self.llm_client.is_configured:
            try:
                system_prompt = (
                    "You are a product and engineering analytics assistant. "
                    "Answer the user's question accurately using only the provided metrics JSON. "
                    "Be clear, concise, and helpful."
                )
                user_prompt = (
                    f"Question: {question}\n\n"
                    f"Database Metrics:\n{metrics}"
                )
                answer_text = self.llm_client.complete(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=0.2,
                )
                used_llm = True
            except LLMClientError as exc:
                logger.warning("Analytics QA falling back to summary: %s", exc)

        return {
            "question": question,
            "answer": answer_text,
            "used_llm": used_llm,
            "metrics": metrics,
        }