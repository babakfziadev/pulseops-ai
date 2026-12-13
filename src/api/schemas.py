from __future__ import annotations

from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class FeedbackCreateRequest(BaseModel):
    text: str = Field(..., min_length=2, description="Raw user feedback text")
    source: str = Field(default="api", max_length=64)
    rating: int | None = Field(default=None, ge=1, le=5)
    severity: str | None = Field(default=None, max_length=32)
    sentiment: str | None = Field(default=None, max_length=32)
    category: str | None = Field(default=None, max_length=64)


class FeedbackResponse(BaseModel):
    id: int
    source: str
    raw_text: str
    cleaned_text: str
    rating: int | None = None
    severity: str
    sentiment: str
    category: str
    duplicate_count: int
    status: str
    qdrant_point_id: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FeedbackIngestResponse(BaseModel):
    feedback: FeedbackResponse
    is_duplicate: bool


class CSVIngestRequest(BaseModel):
    csv_path: str | None = Field(
        default=None,
        description="Optional relative or absolute path to CSV; defaults to configured sample CSV",
    )


class CSVIngestResponse(BaseModel):
    total_received: int
    created_count: int
    deduplicated_count: int
    failed_count: int
    created_feedback_ids: list[int]
    deduplicated_feedback_ids: list[int]


class BugTicketResponse(BaseModel):
    ticket_id: int
    feedback_id: int
    title: str
    root_cause: str
    suggested_fix: str
    used_llm: bool
    notification_sent: bool
    notification_channel: str


class TicketResponse(BaseModel):
    id: int
    feedback_id: int
    title: str
    root_cause: str
    suggested_fix: str
    external_ref: str | None = None
    notified: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AnalyticsQuestionRequest(BaseModel):
    question: str = Field(..., min_length=2)


class AnalyticsQuestionResponse(BaseModel):
    question: str
    answer: str
    used_llm: bool
    metrics: dict[str, Any]