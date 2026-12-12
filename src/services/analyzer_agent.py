from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.core.logger import get_logger
from src.db.postgres import BugTicket, Feedback
from src.services.llm_client import CloudLLMClient, LLMClientError

logger = get_logger(__name__)


@dataclass
class BugAnalysisResult:
    feedback_id: int
    ticket_id: int
    title: str
    root_cause: str
    suggested_fix: str
    used_llm: bool


class BugAnalyzerAgent:
    """Analyzes feedback against product documentation and creates BugTicket records."""

    def __init__(
        self,
        llm_client: CloudLLMClient | None = None,
        docs_path: Path | None = None,
    ) -> None:
        settings = get_settings()
        self.llm_client = llm_client or CloudLLMClient()
        self.docs_path = docs_path or settings.knowledge_base_path

    def load_knowledge_base(self) -> str:
        if not self.docs_path.exists():
            logger.warning("Knowledge base file not found at %s", self.docs_path)
            return ""
        return self.docs_path.read_text(encoding="utf-8")

    def retrieve_relevant_context(self, category: str, feedback_text: str) -> str:
        """Selects relevant sections from product_docs.md based on category and keywords."""
        full_doc = self.load_knowledge_base()
        if not full_doc.strip():
            return "No technical documentation available."

        sections = [sec.strip() for sec in full_doc.split("\n## ") if sec.strip()]
        if len(sections) <= 1:
            return full_doc[:2500]

        cat_lower = (category or "").lower()
        text_lower = (feedback_text or "").lower()
        keyword_map = {
            "billing": ("billing", "payment", "wallet", "پرداخت", "خرید", "تراکنش"),
            "auth": ("auth", "otp", "login", "sms", "ورود", "پیامک", "کد"),
            "network": ("network", "cache", "offline", "اینترنت", "نت", "قطع"),
            "ui": ("ui", "layout", "dark mode", "backlog", "صفحه", "دکمه"),
            "feature": ("feature", "backlog", "export", "امکان", "پیشنهاد"),
        }
        target_terms = keyword_map.get(cat_lower, ())

        matched_sections: list[str] = []
        for idx, sec in enumerate(sections):
            if idx == 0:
                continue
            sec_lower = sec.lower()
            if any(term in sec_lower for term in target_terms) or any(
                term in text_lower for term in ("crash", "payment", "otp", "login", "network")
                if term in sec_lower
            ):
                matched_sections.append("## " + sec)

        if matched_sections:
            return "\n\n".join(matched_sections)
        return "\n\n".join("## " + s for s in sections[1:3])

    @staticmethod
    def _fallback_analysis(feedback: Feedback) -> tuple[str, str, str]:
        short_issue = feedback.cleaned_text[:80]
        title = f"[{feedback.category.upper()}] {short_issue}"
        root_cause = (
            f"Automated triage detected a '{feedback.severity}' issue in category "
            f"'{feedback.category}' (duplicate_count={feedback.duplicate_count}). "
            "Review relevant module logs, edge-case error handling, and external dependency timeouts."
        )
        suggested_fix = (
            "1. Reproduce the reported flow with the exact input/state.\n"
            "2. Check service logs and exception boundaries around the affected module.\n"
            "3. Add regression tests and monitor repeat occurrences."
        )
        return title, root_cause, suggested_fix

    def analyze_and_create_ticket(
        self,
        db: Session,
        feedback: Feedback,
    ) -> BugAnalysisResult:
        context_docs = self.retrieve_relevant_context(
            category=feedback.category,
            feedback_text=feedback.cleaned_text,
        )

        system_prompt = (
            "You are a senior software reliability & QA engineer. "
            "Analyze the user feedback using the provided product documentation context. "
            "Respond strictly in valid JSON with keys: "
            "'title' (concise bug title), 'root_cause' (likely root cause), "
            "'suggested_fix' (actionable engineering fix steps)."
        )
        user_prompt = (
            f"Feedback ID: {feedback.id}\n"
            f"Source: {feedback.source}\n"
            f"Severity: {feedback.severity}\n"
            f"Category: {feedback.category}\n"
            f"Duplicate Count: {feedback.duplicate_count}\n"
            f"User Feedback: {feedback.cleaned_text}\n\n"
            f"Product Documentation Context:\n{context_docs}"
        )

        used_llm = False
        title, root_cause, suggested_fix = self._fallback_analysis(feedback)

        if self.llm_client.is_configured:
            try:
                raw_response = self.llm_client.complete(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=0.2,
                )
                cleaned_json = raw_response.strip()
                if cleaned_json.startswith("```"):
                    cleaned_json = cleaned_json.strip("`")
                    if cleaned_json.lower().startswith("json"):
                        cleaned_json = cleaned_json[4:].strip()
                parsed = json.loads(cleaned_json)
                if isinstance(parsed, dict):
                    title = str(parsed.get("title") or title).strip()
                    root_cause = str(parsed.get("root_cause") or root_cause).strip()
                    suggested_fix = str(parsed.get("suggested_fix") or suggested_fix).strip()
                    used_llm = True
            except (LLMClientError, json.JSONDecodeError) as exc:
                logger.warning(
                    "Falling back to deterministic triage for feedback_id=%d: %s",
                    feedback.id,
                    exc,
                )

        ticket = BugTicket(
            feedback_id=feedback.id,
            title=title[:255],
            root_cause=root_cause,
            suggested_fix=suggested_fix,
            notified=False,
        )
        feedback.status = "analyzed"
        db.add(ticket)
        db.add(feedback)
        db.commit()
        db.refresh(ticket)

        logger.info(
            "Created bug_ticket_id=%d for feedback_id=%d (used_llm=%s)",
            ticket.id,
            feedback.id,
            used_llm,
        )

        return BugAnalysisResult(
            feedback_id=feedback.id,
            ticket_id=ticket.id,
            title=ticket.title,
            root_cause=ticket.root_cause,
            suggested_fix=ticket.suggested_fix,
            used_llm=used_llm,
        )