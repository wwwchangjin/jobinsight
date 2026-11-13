from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Mapping, Sequence

import requests

from jobinsight.config import load_project_env, load_project_settings


class MissingAPIKeyError(RuntimeError):
    """Raised when DeepSeek use is requested without a configured key."""


class DeepSeekAPIError(RuntimeError):
    """A safe, user-facing DeepSeek request or response failure."""


@dataclass(frozen=True, slots=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> "TokenUsage":
        payload = payload or {}

        def integer(name: str) -> int:
            value = payload.get(name, 0)
            return value if isinstance(value, int) and value >= 0 else 0

        prompt = integer("prompt_tokens")
        completion = integer("completion_tokens")
        total = integer("total_tokens") or prompt + completion
        return cls(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DeepSeekResponse:
    content: str
    model: str
    usage: TokenUsage
    request_id: str | None = None


class DeepSeekClient:
    """Small OpenAI-compatible DeepSeek chat-completions client."""

    RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        temperature: float | None = None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        load_project_env()
        settings = load_project_settings()
        llm_settings = settings.get("llm", {})
        deepseek_settings = (
            llm_settings.get("deepseek", {}) if isinstance(llm_settings, dict) else {}
        )
        self.api_key = (api_key or os.getenv("DEEPSEEK_API_KEY") or "").strip()
        if not self.api_key:
            raise MissingAPIKeyError(
                "DEEPSEEK_API_KEY is not configured. Add it to the project .env file "
                "before running DeepSeek extraction."
            )
        self.model = (
            model or os.getenv("DEEPSEEK_MODEL") or deepseek_settings.get("model") or "deepseek-chat"
        )
        self.base_url = str(
            base_url
            or os.getenv("DEEPSEEK_BASE_URL")
            or deepseek_settings.get("base_url")
            or "https://api.deepseek.com"
        ).rstrip("/")
        self.timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else deepseek_settings.get("timeout_seconds", 60)
        )
        self.max_retries = int(
            max_retries if max_retries is not None else deepseek_settings.get("max_retries", 2)
        )
        self.temperature = float(
            temperature if temperature is not None else deepseek_settings.get("temperature", 0.0)
        )
        if self.timeout_seconds <= 0:
            raise ValueError("DeepSeek timeout_seconds must be positive.")
        if self.max_retries < 0:
            raise ValueError("DeepSeek max_retries cannot be negative.")
        if not 0 <= self.temperature <= 2:
            raise ValueError("DeepSeek temperature must be between 0 and 2.")
        self._session = session or requests.Session()
        self._sleep = sleep

    def _safe_text(self, value: Any, *, limit: int = 400) -> str:
        text = str(value or "").replace(self.api_key, "[redacted]")
        text = " ".join(text.split())
        return text[:limit]

    def _api_error(self, response: requests.Response) -> DeepSeekAPIError:
        message: Any = None
        try:
            payload = response.json()
            if isinstance(payload, dict):
                error = payload.get("error")
                if isinstance(error, dict):
                    message = error.get("message") or error.get("code")
                else:
                    message = error
        except (ValueError, json.JSONDecodeError):
            message = None
        safe = self._safe_text(message or response.text or "no response details")
        return DeepSeekAPIError(f"DeepSeek API returned HTTP {response.status_code}: {safe}")

    def chat_json(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        max_tokens: int = 1200,
    ) -> DeepSeekResponse:
        if max_tokens < 1:
            raise ValueError("max_tokens must be positive.")
        payload = {
            "model": self.model,
            "messages": [dict(message) for message in messages],
            "response_format": {"type": "json_object"},
            "temperature": self.temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_error: DeepSeekAPIError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._session.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = DeepSeekAPIError(
                    f"DeepSeek request failed: {self._safe_text(exc.__class__.__name__)}"
                )
            except requests.RequestException as exc:
                raise DeepSeekAPIError(
                    f"DeepSeek request failed: {self._safe_text(exc.__class__.__name__)}"
                ) from exc
            else:
                if response.status_code == 200:
                    try:
                        body = response.json()
                        choice = body["choices"][0]
                        content = choice["message"]["content"]
                    except (ValueError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                        last_error = DeepSeekAPIError(
                            "DeepSeek returned an invalid chat-completions response."
                        )
                    else:
                        if not isinstance(content, str) or not content.strip():
                            last_error = DeepSeekAPIError(
                                "DeepSeek returned empty JSON content."
                            )
                        else:
                            return DeepSeekResponse(
                                content=content.strip(),
                                model=str(body.get("model") or self.model),
                                usage=TokenUsage.from_payload(body.get("usage")),
                                request_id=self._safe_text(body.get("id")) or None,
                            )
                elif response.status_code in self.RETRYABLE_STATUS:
                    last_error = self._api_error(response)
                else:
                    raise self._api_error(response)

            if attempt < self.max_retries:
                self._sleep(min(0.5 * (2**attempt), 4.0))

        assert last_error is not None
        raise last_error


__all__ = [
    "DeepSeekAPIError",
    "DeepSeekClient",
    "DeepSeekResponse",
    "MissingAPIKeyError",
    "TokenUsage",
]
