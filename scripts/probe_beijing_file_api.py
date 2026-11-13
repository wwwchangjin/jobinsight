from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.beijing_file_api import (  # noqa: E402
    SAFE_REQUEST_URL,
    BeijingFileAPIClient,
    assess_download_address,
    parse_download_candidate,
)
from jobinsight.config import get_beijing_user_key, load_project_env  # noqa: E402
from jobinsight.http import HTTPRequestError  # noqa: E402


EVIDENCE_PATH = ROOT / "data" / "raw" / "beijing_file_api_probe_response.json"


def main() -> int:
    load_project_env(ROOT / ".env")
    key = get_beijing_user_key()
    client = BeijingFileAPIClient(key)
    try:
        response = client.request_once()
    except HTTPRequestError as exc:
        evidence = {
            "status": "failed",
            "safe_request_url": SAFE_REQUEST_URL,
            "http_status": exc.status_code,
            "error_type": exc.error_type,
            "message": str(exc),
            "response_excerpt": exc.response_body,
        }
        _write_evidence(evidence)
        print(
            json.dumps(
                {
                    "status": "failed",
                    "http_status": exc.status_code,
                    "error_type": exc.error_type,
                    "evidence": str(EVIDENCE_PATH.relative_to(ROOT)),
                },
                ensure_ascii=False,
            )
        )
        return 1

    candidate = parse_download_candidate(response)
    trusted = False
    trust_reason = "no documented address field found"
    if candidate is not None:
        trusted, trust_reason = assess_download_address(candidate)
    evidence = {
        "status": "success",
        "safe_request_url": SAFE_REQUEST_URL,
        "http_status": response.status,
        "content_type": response.content_type,
        "response_size_bytes": response.size_bytes,
        "redirect_present": response.redirect_url is not None,
        "body_excerpt": response.body_text[:2000],
        "download_candidate": (
            {
                "id": candidate.file_id,
                "name": candidate.name,
                "update": candidate.updated_at,
                "address": candidate.address,
                "trusted": trusted,
                "trust_reason": trust_reason,
            }
            if candidate is not None
            else None
        ),
    }
    _write_evidence(evidence)
    print(
        json.dumps(
            {
                "status": "success",
                "http_status": response.status,
                "content_type": response.content_type,
                "response_size_bytes": response.size_bytes,
                "download_candidate_found": candidate is not None,
                "download_candidate_trusted": trusted,
                "evidence": str(EVIDENCE_PATH.relative_to(ROOT)),
            },
            ensure_ascii=False,
        )
    )
    return 0


def _write_evidence(payload: dict[str, object]) -> None:
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit(main())
