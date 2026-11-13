from __future__ import annotations

import json
import socket
import subprocess
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .models import HTTPResult
from .security import redact_secret


class HTTPRequestError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_type: str = "network",
        response_body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type
        self.response_body = response_body


class HTTPClient:
    def __init__(
        self,
        user_agent: str = "JobInsight-A0/0.1 (course research)",
        timeout: float = 20,
        opener: Callable[..., object] | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self._opener = opener or urlopen

    def get_json(
        self,
        url: str,
        *,
        safe_url: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> HTTPResult:
        display_url = safe_url or url
        request_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        request_headers.update(headers or {})
        request = Request(
            url,
            method="GET",
            headers=request_headers,
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                status = int(getattr(response, "status", response.getcode()))
                final_url = display_url if safe_url else str(response.geturl())
        except HTTPError as exc:
            body = _safe_http_error_body(exc)
            reason = str(getattr(exc, "reason", "HTTP error"))
            raise HTTPRequestError(
                f"GET {display_url} returned HTTP {exc.code}: {reason}",
                status_code=int(exc.code),
                error_type="http_status",
                response_body=body,
            ) from exc
        except (URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", None)
            reason_text = type(reason).__name__ if reason is not None else type(exc).__name__
            raise HTTPRequestError(
                f"GET {display_url} failed ({reason_text})",
                error_type="network",
            ) from exc

        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPRequestError(
                f"GET {display_url} returned invalid JSON",
                status_code=status,
                error_type="invalid_json",
                response_body=raw[:1000],
            ) from exc
        return HTTPResult(status=status, url=final_url, payload=payload, raw_text=raw)


def _safe_http_error_body(exc: HTTPError) -> str | None:
    try:
        body = exc.read(1000)
    except (OSError, AttributeError):
        return None
    if not body:
        return None
    return body.decode("utf-8", errors="replace")


class CurlHTTPClient:
    """Schannel-backed JSON client for Windows sites incompatible with OpenSSL.

    The URL is sent to curl through stdin rather than the process command line, so
    path credentials do not appear in process listings or command logs.
    """

    _STATUS_MARKER = "\n__JOBINSIGHT_HTTP_STATUS__:"

    def __init__(
        self,
        user_agent: str = "JobInsight-A1/0.1 (course research)",
        timeout: int = 30,
        runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self._runner = runner or subprocess.run

    def get_json(
        self,
        url: str,
        *,
        safe_url: str,
        sensitive_values: tuple[str, ...] = (),
    ) -> HTTPResult:
        config = "\n".join(
            (
                "silent",
                "show-error",
                "location",
                f"max-time = {self.timeout}",
                "connect-timeout = 10",
                'header = "Accept: application/json"',
                f'user-agent = "{self.user_agent}"',
                f'url = "{url}"',
            )
        )
        try:
            completed = self._runner(
                ["curl.exe", "--config", "-", "--write-out", self._STATUS_MARKER + "%{http_code}"],
                input=config.encode("utf-8"),
                capture_output=True,
                timeout=self.timeout + 5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPRequestError(
                f"GET {safe_url} failed (curl transport)", error_type="network"
            ) from exc
        if completed.returncode != 0:
            raise HTTPRequestError(
                f"GET {safe_url} failed (curl exit {completed.returncode})",
                error_type="network",
            )
        try:
            stdout = completed.stdout.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise HTTPRequestError(
                f"GET {safe_url} returned non-UTF-8 data",
                error_type="invalid_encoding",
            ) from exc
        if self._STATUS_MARKER not in stdout:
            raise HTTPRequestError(
                f"GET {safe_url} failed (missing HTTP status)", error_type="network"
            )
        raw, status_text = stdout.rsplit(self._STATUS_MARKER, 1)
        try:
            status = int(status_text.strip())
        except ValueError as exc:
            raise HTTPRequestError(
                f"GET {safe_url} failed (invalid HTTP status)", error_type="network"
            ) from exc
        safe_body = raw
        for secret in sensitive_values:
            safe_body = redact_secret(safe_body, secret) or ""
        if status < 200 or status >= 300:
            raise HTTPRequestError(
                f"GET {safe_url} returned HTTP {status}",
                status_code=status,
                error_type="http_status",
                response_body=safe_body[:1000] or None,
            )
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPRequestError(
                f"GET {safe_url} returned invalid JSON",
                status_code=status,
                error_type="invalid_json",
                response_body=safe_body[:1000],
            ) from exc
        return HTTPResult(status=status, url=safe_url, payload=payload, raw_text=raw)

