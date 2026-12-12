from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import pandas as pd
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.core.logger import get_logger
from src.db.postgres import Feedback
from src.db.qdrant_store import QdrantFeedbackStore
from src.ml.predictor import FeedbackClassifierPredictor

logger = get_logger(__name__)


@dataclass
class FeedbackInput:
    text: str
    source: str = "api"
    rating: int | None = None
    severity: str | None = None
    sentiment: str | None = None
    category: str | None = None


@dataclass
class ETLBatchReport:
    total_received: int = 0
    created_count: int = 0
    deduplicated_count: int = 0
    failed_count: int = 0
    created_feedback_ids: list[int] = field(default_factory=list)
    deduplicated_feedback_ids: list[int] = field(default_factory=list)


class FeedbackETLPipeline:
    """Extracts, transforms, deduplicates, and loads user feedbacks into Postgres & Qdrant."""

    def __init__(
        self,
        qdrant_store: QdrantFeedbackStore | None = None,
        predictor: FeedbackClassifierPredictor | None = None,
        dedup_threshold: float | None = None,
    ) -> None:
        settings = get_settings()
        self.qdrant_store = qdrant_store or QdrantFeedbackStore()
        self.predictor = predictor or FeedbackClassifierPredictor()
        self.dedup_threshold = (
            dedup_threshold
            if dedup_threshold is not None
            else settings.dedup_similarity_threshold
        )

    @staticmethod
    def normalize_text(text: str) -> str:
        return " ".join(str(text).strip().split())

    def extract_from_csv(self, csv_path: Path) -> list[FeedbackInput]:
        if not csv_path.exists():
            raise FileNotFoundError(f"Input CSV not found at: {csv_path}")

        df = pd.read_csv(csv_path, encoding="utf-8")
        if "text" not in df.columns:
            raise ValueError("CSV file must contain a 'text' column.")

        df = df.dropna(subset=["text"]).copy()
        records: list[FeedbackInput] = []

        for _, row in df.iterrows():
            raw_text = str(row["text"]).strip()
            if not raw_text:
                continue

            rating_val: int | None = None
            if "rating" in df.columns and pd.notna(row["rating"]):
                try:
                    rating_val = int(row["rating"])
                except (ValueError, TypeError):
                    rating_val = None

            source_val = (
                str(row["source"]).strip()
                if "source" in df.columns and pd.notna(row["source"])
                else "csv"
            )
            severity_val = (
                str(row["severity"]).strip()
                if "severity" in df.columns and pd.notna(row["severity"])
                else None
            )
            sentiment_val = (
                str(row["sentiment"]).strip()
                if "sentiment" in df.columns and pd.notna(row["sentiment"])
                else None
            )
            category_val = (
                str(row["category"]).strip()
                if "category" in df.columns and pd.notna(row["category"])
                else None
            )

            records.append(
                FeedbackInput(
                    text=raw_text,
                    source=source_val,
                    rating=rating_val,
                    severity=severity_val,
                    sentiment=sentiment_val,
                    category=category_val,
                )
            )

        return records

    def process_single(self, db: Session, item: FeedbackInput) -> tuple[Feedback, bool]:
        """Processes one feedback item. Returns (Feedback, is_duplicate)."""
        cleaned = self.normalize_text(item.text)
        if not cleaned:
            raise ValueError("Feedback text cannot be empty after normalization.")

        # 1. Check semantic similarity in Qdrant for deduplication
        similar_matches = self.qdrant_store.find_similar(
            text=cleaned,
            score_threshold=self.dedup_threshold,
            limit=1,
        )

        if similar_matches:
            top_match = similar_matches[0]
            existing_fb = (
                db.query(Feedback)
                .filter(Feedback.id == top_match.feedback_id)
                .first()
            )
            if existing_fb is not None:
                existing_fb.duplicate_count += 1
                db.add(existing_fb)
                db.commit()
                db.refresh(existing_fb)
                logger.info(
                    "Duplicate detected (score=%.4f) -> merged into feedback_id=%d (count=%d)",
                    top_match.score,
                    existing_fb.id,
                    existing_fb.duplicate_count,
                )
                return existing_fb, True

        # 2. Predict severity, sentiment, and category if not explicitly supplied
        prediction = self.predictor.predict(cleaned)
        final_severity = item.severity or prediction.severity
        final_sentiment = item.sentiment or prediction.sentiment
        final_category = item.category or prediction.category

        # 3. Insert new record into PostgreSQL
        feedback = Feedback(
            source=item.source,
            raw_text=item.text,
            cleaned_text=cleaned,
            rating=item.rating,
            severity=final_severity,
            sentiment=final_sentiment,
            category=final_category,
            duplicate_count=1,
            status="new",
        )
        db.add(feedback)
        db.commit()
        db.refresh(feedback)

        # 4. Upsert vector into Qdrant and link point ID
        point_payload: dict[str, Any] = {
            "source": feedback.source,
            "severity": feedback.severity,
            "category": feedback.category,
        }
        point_id = self.qdrant_store.upsert_feedback(
            feedback_id=feedback.id,
            text=feedback.cleaned_text,
            payload=point_payload,
        )
        feedback.qdrant_point_id = point_id
        db.add(feedback)
        db.commit()
        db.refresh(feedback)

        logger.info(
            "Created feedback_id=%d | severity=%s | category=%s",
            feedback.id,
            feedback.severity,
            feedback.category,
        )
        return feedback, False

    def run_batch(self, db: Session, items: list[FeedbackInput]) -> ETLBatchReport:
        report = ETLBatchReport(total_received=len(items))

        for item in items:
            try:
                fb, is_dup = self.process_single(db, item)
                if is_dup:
                    report.deduplicated_count += 1
                    report.deduplicated_feedback_ids.append(fb.id)
                else:
                    report.created_count += 1
                    report.created_feedback_ids.append(fb.id)
            except Exception as exc:
                db.rollback()
                report.failed_count += 1
                logger.error("Failed processing feedback '%s': %s", item.text[:60], exc)

        return report