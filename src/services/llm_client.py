from __future__ import annotations

from openai import OpenAI

from src.core.config import get_settings
from src.core.logger import get_logger

logger = get_logger(__name__)


class LLMClientError(RuntimeError):
    """Raised when the cloud LLM service is unconfigured or fails."""


class CloudLLMClient:
    """Wrapper around an OpenAI-compatible chat completion endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.llm_api_key).strip()
        self.base_url = (
            base_url if base_url is not None else settings.llm_base_url
        ).strip()
        self.model = (model if model is not None else settings.llm_model).strip()
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.llm_timeout_seconds
        )
        self._client: OpenAI | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    @property
    def client(self) -> OpenAI:
        if not self.api_key:
            raise LLMClientError(
                "LLM_API_KEY is not configured. Set LLM_API_KEY in your .env file."
            )
        if self._client is None:
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url or None,
                timeout=float(self.timeout_seconds),
            )
        return self._client

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> str:
        """Sends a chat completion prompt and returns the trimmed text response."""
        client = self.client
        try:
            response = client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = response.choices[0].message.content or ""
            return content.strip()
        except Exception as exc:
            logger.error("Cloud LLM request failed (model=%s): %s", self.model, exc)
            raise LLMClientError(f"LLM request failed: {exc}") from exc