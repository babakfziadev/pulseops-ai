from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import joblib
import numpy as np
from sentence_transformers import SentenceTransformer

from src.core.config import get_settings
from src.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class PredictionResult:
    severity: str
    confidence: float
    sentiment: str
    category: str


class FeedbackClassifierPredictor:
    """Loads the trained lightweight classifier and predicts feedback metadata."""

    def __init__(
        self,
        model_path: Path | None = None,
        embedding_model_name: str | None = None,
    ) -> None:
        settings = get_settings()
        self.model_path: Path = model_path or settings.classifier_model_path
        self.embedding_model_name: str = (
            embedding_model_name or settings.local_embedding_model
        )
        self._artifact: dict[str, Any] | None = None
        self._embedder: SentenceTransformer | None = None

    @property
    def embedder(self) -> SentenceTransformer:
        if self._embedder is None:
            model_to_load = (
                self._artifact.get("embedding_model_name")
                if isinstance(self._artifact, dict) and self._artifact.get("embedding_model_name")
                else self.embedding_model_name
            )
            self._embedder = SentenceTransformer(model_to_load)
        return self._embedder

    def load(self) -> dict[str, Any]:
        if self._artifact is None:
            if not self.model_path.exists():
                raise FileNotFoundError(
                    f"Trained model not found at {self.model_path}. Run train_classifier.py first."
                )
            self._artifact = joblib.load(self.model_path)
        return self._artifact

    @staticmethod
    def _infer_sentiment(text: str, severity: str) -> str:
        lowered = text.lower()
        positive_tokens = ("عالی", "خوب", "ممنون", "دستتون درد نکنه", "عالیه", "good", "great", "awesome")
        if any(token in lowered for token in positive_tokens):
            return "positive"
        if severity == "critical":
            return "negative"
        return "neutral"

    @staticmethod
    def _infer_category(text: str) -> str:
        lowered = text.lower()
        if any(k in lowered for k in ("پرداخت", "خرید", "تراکنش", "پول", "کیف پول", "payment", "billing")):
            return "billing"
        if any(k in lowered for k in ("ورود", "پیامک", "کد", "اکانت", "لاگین", "login", "auth", "otp")):
            return "auth"
        if any(k in lowered for k in ("اینترنت", "نت", "قطع", "سرعت", "لود", "network", "cache")):
            return "network"
        if any(k in lowered for k in ("دکمه", "صفحه", "رنگ", "نمایش", "ui", "ظاهر")):
            return "ui"
        if any(k in lowered for k in ("اضافه", "کاش", "پیشنهاد", "امکان", "feature")):
            return "feature"
        return "general"

    def predict(self, text: str, vector: list[float] | None = None) -> PredictionResult:
        artifact = self.load()
        model = artifact["model"]

        if vector is not None:
            features = np.array([vector], dtype=np.float32)
        else:
            emb = self.embedder.encode(text, normalize_embeddings=True)
            features = np.array([emb], dtype=np.float32)

        pred_label = str(model.predict(features)[0])
        confidence = 0.8
        if hasattr(model, "predict_proba"):
            probs = model.predict_proba(features)[0]
            confidence = float(np.max(probs))

        sentiment = self._infer_sentiment(text, pred_label)
        category = self._infer_category(text)

        return PredictionResult(
            severity=pred_label,
            confidence=round(confidence, 4),
            sentiment=sentiment,
            category=category,
        )