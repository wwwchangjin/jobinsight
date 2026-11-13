from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any


def _normalized(value: Any) -> str:
    text = "" if value is None else str(value)
    return " ".join(unicodedata.normalize("NFKC", text).lower().split())


def content_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.blake2b(canonical, digest_size=20).hexdigest()


def job_dedupe_key(
    company_name: str | None,
    job_title: str | None,
    province: str | None,
    city: str | None,
    job_description: str | None,
) -> str:
    parts = [company_name, job_title, province, city, job_description]
    canonical = "\x1f".join(_normalized(part) for part in parts).encode("utf-8")
    return hashlib.blake2b(canonical, digest_size=20).hexdigest()

