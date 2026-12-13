from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any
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
    """Sends bug/alert notifications via configured webhook with retries and DB status sync."""

    def __init__(
        self,
        webhook_url: str | None = None,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        settings = get_settings()
        self.webhook_url = (
            webhook_url if webhook_url is not None else settings.alert_webhook_url
        ).strip()
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.retry_backoff_seconds = max(0.0, retry_backoff_seconds)

    @staticmethod
    def build_payload(ticket: BugTicket) -> dict[str, Any]:
        return {
            "event": "bug_ticket.created",
            "ticket_id": ticket.id,
            "feedback_id": ticket.feedback_id,
            "title": ticket.title,
            "root_cause": ticket.root_cause,
            "suggested_fix": ticket.suggested_fix,
        }

    @staticmethod
    def _is_valid_http_url(url: str) -> bool:
        return url.startswith("http://") or url.startswith("https://")

    def notify_ticket(self, db: Session, ticket: BugTicket) -> NotificationResult:
        payload = self.build_payload(ticket)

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

        if not self._is_valid_http_url(self.webhook_url):
            logger.warning(
                "Invalid ALERT_WEBHOOK_URL '%s' for ticket_id=%d",
                self.webhook_url,
                ticket.id,
            )
            return NotificationResult(
                ticket_id=ticket.id,
                sent=False,
                channel="webhook",
                detail="Invalid ALERT_WEBHOOK_URL scheme; expected http:// or https://.",
            )

        last_error = ""
        attempts = self.max_retries + 1

        with httpx.Client(timeout=self.timeout_seconds) as client:
            for attempt in range(1, attempts + 1):
                try:
                    response = client.post(self.webhook_url, json=payload)
                    response.raise_for_status()

                    ticket.notified = True
                    if not ticket.external_ref:
                        ticket.external_ref = f"webhook:{response.status_code}"
                    db.add(ticket)
                    db.commit()
                    db.refresh(ticket)

                    logger.info(
                        "Sent webhook alert for ticket_id=%d on attempt %d/%d (status=%d)",
                        ticket.id,
                        attempt,
                        attempts,
                        response.status_code,
                    )
                    return NotificationResult(
                        ticket_id=ticket.id,
                        sent=True,
                        channel="webhook",
                        detail=f"Delivered with HTTP {response.status_code}",
                    )
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code
                    last_error = f"HTTP {status_code}: {exc.response.text[:200]}"
                    should_retry = status_code >= 500 and attempt < attempts
                    logger.warning(
                        "Webhook HTTP error for ticket_id=%d (attempt %d/%d): %s",
                        ticket.id,
                        attempt,
                        attempts,
                        last_error,
                    )
                    if not should_retry:
                        break
                except httpx.RequestError as exc:
                    last_error = str(exc)
                    should_retry = attempt < attempts
                    logger.warning(
                        "Webhook network error for ticket_id=%d (attempt %d/%d): %s",
                        ticket.id,
                        attempt,
                        attempts,
                        last_error,
                    )
                    if not should_retry:
                        break
                except Exception as exc:
                    db.rollback()
                    last_error = str(exc)
                    logger.error(
                        "Unexpected error notifying ticket_id=%d: %s",
                        ticket.id,
                        last_error,
                    )
                    break

                if self.retry_backoff_seconds > 0:
                    time.sleep(self.retry_backoff_seconds * attempt)

        logger.error("Failed to send webhook for ticket_id=%d: %s", ticket.id, last_error)
        return NotificationResult(
            ticket_id=ticket.id,
            sent=False,
            channel="webhook",
            detail=last_error or "Webhook delivery failed.",
        )