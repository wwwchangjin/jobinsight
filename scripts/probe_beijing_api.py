from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import get_beijing_user_key, load_project_env  # noqa: E402
from jobinsight.collectors.beijing_open_data import (  # noqa: E402
    BeijingOpenDataClient,
)
from jobinsight.http import HTTPRequestError  # noqa: E402
from jobinsight.security import redact_secret  # noqa: E402


SAFE_REQUEST_URL = BeijingOpenDataClient.safe_request_url(1, 10)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def _shape(payload: object) -> dict[str, object]:
    if isinstance(payload, dict):
        summary: dict[str, object] = {
            "top_level_type": "object",
            "top_level_keys": sorted(str(key) for key in payload),
        }
        for key, value in payload.items():
            if isinstance(value, list):
                summary["list_key"] = str(key)
                summary["list_length"] = len(value)
                if value and isinstance(value[0], dict):
                    summary["record_keys"] = sorted(str(field) for field in value[0])
                break
        return summary
    if isinstance(payload, list):
        summary = {"top_level_type": "array", "list_length": len(payload)}
        if payload and isinstance(payload[0], dict):
            summary["record_keys"] = sorted(str(field) for field in payload[0])
        return summary
    return {"top_level_type": type(payload).__name__}


def main() -> int:
    load_project_env(ROOT / ".env", override=False)
    user_key = get_beijing_user_key(required=True)
    try:
        result = BeijingOpenDataClient(user_key).request_page(1, 10)
    except HTTPRequestError as exc:
        error = {
            "status": "failed",
            "safe_request_url": SAFE_REQUEST_URL,
            "http_status": exc.status_code,
            "error_type": exc.error_type,
            "message": redact_secret(str(exc), user_key),
            "response_excerpt": redact_secret(exc.response_body, user_key),
        }
        _write_json(ROOT / "data" / "raw" / "beijing_api_probe_error.json", error)
        print(json.dumps({key: value for key, value in error.items() if key != "response_excerpt"}, ensure_ascii=False, indent=2))
        return 1

    date_stamp = datetime.now(
        timezone(timedelta(hours=8), name="Asia/Shanghai")
    ).strftime("%Y%m%d")
    output = ROOT / "data" / "raw" / f"beijing_api_probe_{date_stamp}.json"
    _write_json(
        output,
        {
            "source": "beijing_open_recruitment_jobs",
            "safe_request_url": SAFE_REQUEST_URL,
            "http_status": result.status,
            "response": result.payload,
        },
    )
    summary = {
        "status": "success",
        "safe_request_url": SAFE_REQUEST_URL,
        "http_status": result.status,
        **_shape(result.payload),
        "saved_to": str(output.relative_to(ROOT)),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
