from __future__ import annotations

from dataclasses import dataclass
import httpx
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.core.logger import get_logger
from src.db.postgres import BugTicket

logger = get_logger(__name__)


@dataclass
class NotificationResult:
    ticket_id: int
    sent: bool
    channel: str
    detail: str


class AlertNotifier:
    """Sends bug/alert notifications via configured webhook or logs them safely."""

    def __init__(self, webhook_url: str | None = None, timeout_seconds: float = 10.0) -> None:
        settings = get_settings()
        self.webhook_url = (
            webhook_url if webhook_url is not None else settings.alert_webhook_url
        ).strip()
        self.timeout_seconds = timeout_seconds

    def notify_ticket(self, db: Session, ticket: BugTicket) -> NotificationResult:
        payload = {
            "ticket_id": ticket.id,
            "feedback_id": ticket.feedback_id,
            "title": ticket.title,
            "root_cause": ticket.root_cause,
            "suggested_fix": ticket.suggested_fix,
        }

        if not self.webhook_url:
            logger.info(
                "Webhook not configured; logged alert for ticket_id=%d ('%s')",
                ticket.id,
                ticket.title,
            )
            return NotificationResult(
                ticket_id=ticket.id,
                sent=False,
                channel="log_only",
                detail="ALERT_WEBHOOK_URL is empty; alert recorded in logs.",
            )

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(self.webhook_url, json=payload)
                response.raise_for_status()

            ticket.notified = True
            db.add(ticket)
            db.commit()
            db.refresh(ticket)
            logger.info("Sent webhook alert for ticket_id=%d (status=%d)", ticket.id, response.status_code)
            return NotificationResult(
                ticket_id=ticket.id,
                sent=True,
                channel="webhook",
                detail=f"Delivered with HTTP {response.status_code}",
            )
        except Exception as exc:
            logger.error("Failed to send webhook for ticket_id=%d: %s", ticket.id, exc)
            return NotificationResult(
                ticket_id=ticket.id,
                sent=False,
                channel="webhook",
                detail=str(exc),
            )