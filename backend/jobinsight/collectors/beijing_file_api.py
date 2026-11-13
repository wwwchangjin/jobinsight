from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlencode, urljoin, urlparse

from jobinsight.http import HTTPRequestError
from jobinsight.security import redact_secret


FILE_API_ENDPOINT = "https://data.beijing.gov.cn/cms/web/bjdata/api/userApply.jsp"
CSV_FILE_ID = "6ed5537f8f294269a88087e18549963f78570"
SAFE_REQUEST_URL = f"{FILE_API_ENDPOINT}?id={CSV_FILE_ID}&key={{userKey}}"


@dataclass(frozen=True, slots=True)
class FileAPIResponse:
    status: int
    content_type: str | None
    size_bytes: int | None
    redirect_url: str | None
    body_text: str


@dataclass(frozen=True, slots=True)
class FileDownloadCandidate:
    file_id: str | None
    name: str | None
    updated_at: str | None
    address: str


class BeijingFileAPIClient:
    """Credential-safe client for the platform's documented file metadata API.

    Redirects are intentionally not followed. The credential-bearing URL is sent
    to curl through stdin and is never part of the process command line.
    """

    _MARKER = b"\n__JOBINSIGHT_FILE_API_META__:"

    def __init__(
        self,
        user_key: str,
        *,
        timeout: int = 30,
        runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
    ) -> None:
        if not user_key.strip():
            raise ValueError("user_key must not be empty")
        self._user_key = user_key.strip()
        self.timeout = timeout
        self._runner = runner or subprocess.run

    def request_once(self, file_id: str = CSV_FILE_ID) -> FileAPIResponse:
        if file_id != CSV_FILE_ID:
            raise ValueError("A1 supplemental probe is restricted to the approved CSV file ID")
        query = urlencode({"id": file_id, "key": self._user_key})
        url = f"{FILE_API_ENDPOINT}?{query}"
        config = "\n".join(
            (
                "silent",
                "show-error",
                f"max-time = {self.timeout}",
                "connect-timeout = 10",
                "max-filesize = 2097152",
                'header = "Accept: application/json, text/plain, */*"',
                'user-agent = "JobInsight-A1/0.1 (course research)"',
                f'url = "{url}"',
            )
        )
        write_out = self._MARKER.decode("ascii") + (
            "%{http_code}\t%{content_type}\t%{size_download}\t%{redirect_url}"
        )
        try:
            completed = self._runner(
                ["curl.exe", "--config", "-", "--write-out", write_out],
                input=config.encode("utf-8"),
                capture_output=True,
                timeout=self.timeout + 5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPRequestError(
                f"GET {SAFE_REQUEST_URL} failed (curl transport)", error_type="network"
            ) from exc
        if completed.returncode != 0:
            raise HTTPRequestError(
                f"GET {SAFE_REQUEST_URL} failed (curl exit {completed.returncode})",
                error_type="network",
            )
        if self._MARKER not in completed.stdout:
            raise HTTPRequestError(
                f"GET {SAFE_REQUEST_URL} failed (missing response metadata)",
                error_type="network",
            )
        body, metadata = completed.stdout.rsplit(self._MARKER, 1)
        try:
            status_text, content_type, size_text, redirect_url = (
                metadata.decode("utf-8", errors="strict").rstrip("\r\n").split("\t", 3)
            )
            status = int(status_text)
            size_bytes = int(float(size_text))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPRequestError(
                f"GET {SAFE_REQUEST_URL} failed (invalid response metadata)",
                error_type="network",
            ) from exc

        body_text = _decode_text(body)
        body_text = redact_secret(body_text, self._user_key) or ""
        safe_redirect = redact_secret(redirect_url, self._user_key) or None
        if status < 200 or status >= 300:
            raise HTTPRequestError(
                f"GET {SAFE_REQUEST_URL} returned HTTP {status}",
                status_code=status,
                error_type="http_status",
                response_body=body_text[:1000] or None,
            )
        return FileAPIResponse(
            status=status,
            content_type=content_type or None,
            size_bytes=size_bytes,
            redirect_url=safe_redirect,
            body_text=body_text,
        )


def parse_download_candidate(response: FileAPIResponse) -> FileDownloadCandidate | None:
    """Parse only the four fields documented by the official file API page."""

    try:
        payload = json.loads(response.body_text)
    except json.JSONDecodeError:
        return None
    record = _find_address_record(payload)
    if record is None:
        return None
    address = record.get("address")
    if not isinstance(address, str) or not address.strip():
        return None
    return FileDownloadCandidate(
        file_id=_optional_text(record.get("id")),
        name=_optional_text(record.get("name")),
        updated_at=_optional_text(record.get("update") or record.get("update_date")),
        address=urljoin(FILE_API_ENDPOINT, address.strip()),
    )


def assess_download_address(candidate: FileDownloadCandidate) -> tuple[bool, str]:
    parsed = urlparse(candidate.address)
    if parsed.scheme.lower() != "https":
        return False, "download address is not HTTPS"
    if parsed.username or parsed.password:
        return False, "download address contains embedded credentials"
    hostname = (parsed.hostname or "").lower()
    if hostname != "data.beijing.gov.cn" and not hostname.endswith(".beijing.gov.cn"):
        return False, "download host is outside the official beijing.gov.cn domain"
    name_hint = (candidate.name or "").lower()
    if not parsed.path.lower().endswith(".csv") and not name_hint.endswith(".csv"):
        return False, "response does not identify a CSV file"
    return True, "official HTTPS CSV address"


def _find_address_record(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict):
        if "address" in payload:
            return payload
        for value in payload.values():
            found = _find_address_record(value)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_address_record(value)
            if found is not None:
                return found
    return None


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
