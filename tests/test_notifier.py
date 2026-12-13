from __future__ import annotations

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.db.postgres import Base, BugTicket, Feedback
from src.services.notifier import AlertNotifier


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(bind=engine)
    return SessionTesting()


def _seed_ticket(db: Session) -> BugTicket:
    feedback = Feedback(
        source="api",
        raw_text="Payment failed on checkout",
        cleaned_text="payment failed on checkout",
        severity="high",
        sentiment="negative",
        category="billing",
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    ticket = BugTicket(
        feedback_id=feedback.id,
        title="[BILLING] Payment failed on checkout",
        root_cause="Gateway timeout",
        suggested_fix="Add retry and inspect gateway logs",
        notified=False,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket


def test_notify_without_webhook_url_logs_only() -> None:
    db = _make_session()
    ticket = _seed_ticket(db)

    notifier = AlertNotifier(webhook_url="")
    result = notifier.notify_ticket(db=db, ticket=ticket)

    assert result.sent is False
    assert result.channel == "log_only"
    assert ticket.notified is False


def test_notify_with_valid_webhook_marks_ticket_notified(monkeypatch) -> None:
    db = _make_session()
    ticket = _seed_ticket(db)

    captured: dict[str, object] = {}

    class DummyClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "DummyClient":
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, url: str, json: dict) -> httpx.Response:
            captured["url"] = url
            captured["json"] = json
            request = httpx.Request("POST", url)
            return httpx.Response(200, request=request, json={"ok": True})

    monkeypatch.setattr(httpx, "Client", DummyClient)

    notifier = AlertNotifier(webhook_url="https://example.com/webhook", max_retries=0)
    result = notifier.notify_ticket(db=db, ticket=ticket)

    assert result.sent is True
    assert result.channel == "webhook"
    assert captured["url"] == "https://example.com/webhook"
    assert ticket.notified is True
    assert ticket.external_ref == "webhook:200"