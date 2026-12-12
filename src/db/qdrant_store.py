from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

from src.core.config import get_settings
from src.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class SimilarMatch:
    point_id: str
    feedback_id: int
    score: float
    payload: dict[str, Any]


class QdrantFeedbackStore:
    """Manages local text embeddings and vector similarity search in Qdrant."""

    def __init__(self) -> None:
        settings = get_settings()
        self.host: str = settings.qdrant_host
        self.port: int = settings.qdrant_port
        self.collection_name: str = settings.qdrant_collection
        self.model_name: str = settings.local_embedding_model
        self.expected_dim: int = settings.embedding_dim

        self._client: QdrantClient | None = None
        self._embedder: SentenceTransformer | None = None

    @property
    def client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(host=self.host, port=self.port)
        return self._client

    @property
    def embedder(self) -> SentenceTransformer:
        if self._embedder is None:
            logger.info("Loading local embedding model: %s", self.model_name)
            self._embedder = SentenceTransformer(self.model_name)
        return self._embedder

    def embed_text(self, text: str) -> list[float]:
        """Encodes a single text into a normalized vector using the local model."""
        vector = self.embedder.encode(text, normalize_embeddings=True)
        return vector.tolist()

    def embed_batch(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        """Encodes a list of texts in small batches to keep memory usage low."""
        if not texts:
            return []
        vectors = self.embedder.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors.tolist()

    def ensure_collection(self, vector_size: int | None = None) -> None:
        """Creates the Qdrant collection if it does not already exist."""
        dim = vector_size or self.expected_dim
        collections_response = self.client.get_collections()
        existing_names = {col.name for col in collections_response.collections}

        if self.collection_name not in existing_names:
            logger.info(
                "Creating Qdrant collection '%s' with size=%d",
                self.collection_name,
                dim,
            )
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def upsert_feedback(
        self,
        feedback_id: int,
        text: str,
        payload: dict[str, Any] | None = None,
        point_id: str | None = None,
    ) -> str:
        """Embeds a feedback text and upserts it into Qdrant, returning the point ID."""
        vector = self.embed_text(text)
        self.ensure_collection(vector_size=len(vector))

        pid = point_id or str(uuid.uuid4())
        point_payload: dict[str, Any] = {
            "feedback_id": feedback_id,
            "text": text,
        }
        if payload:
            point_payload.update(payload)

        point = PointStruct(id=pid, vector=vector, payload=point_payload)
        self.client.upsert(collection_name=self.collection_name, points=[point])
        return pid

    def find_similar(
        self,
        text: str,
        score_threshold: float = 0.86,
        limit: int = 3,
    ) -> list[SimilarMatch]:
        """Searches Qdrant for semantically similar feedbacks above score_threshold."""
        vector = self.embed_text(text)
        self.ensure_collection(vector_size=len(vector))

        # Support both newer query_points and older search methods safely
        if hasattr(self.client, "query_points"):
            response = self.client.query_points(
                collection_name=self.collection_name,
                query=vector,
                limit=limit,
                score_threshold=score_threshold,
                with_payload=True,
            )
            hits = response.points
        else:
            hits = self.client.search(
                collection_name=self.collection_name,
                query_vector=vector,
                limit=limit,
                score_threshold=score_threshold,
                with_payload=True,
            )

        matches: list[SimilarMatch] = []
        for hit in hits:
            hit_payload = dict(hit.payload or {})
            fb_id = hit_payload.get("feedback_id")
            if fb_id is None:
                continue
            matches.append(
                SimilarMatch(
                    point_id=str(hit.id),
                    feedback_id=int(fb_id),
                    score=float(hit.score),
                    payload=hit_payload,
                )
            )

        matches.sort(key=lambda item: item.score, reverse=True)
        return matches