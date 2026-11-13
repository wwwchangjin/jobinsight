from __future__ import annotations

from urllib.parse import quote, quote_plus


REDACTED = "[REDACTED]"


def redact_secret(text: str | None, secret: str | None) -> str | None:
    if text is None or not secret:
        return text
    redacted = text
    variants = {secret, quote(secret, safe=""), quote_plus(secret)}
    for variant in variants:
        if variant:
            redacted = redacted.replace(variant, REDACTED)
    return redacted

