from __future__ import annotations

from .models import SourcePolicy


class LicenseError(PermissionError):
    """Raised before any collection when the source is not authorized."""


ALLOWED_LICENSE_STATES = frozenset({"confirmed", "authorized"})


def assert_collectable(policy: SourcePolicy) -> None:
    if policy.license_status not in ALLOWED_LICENSE_STATES:
        raise LicenseError(
            f"Source {policy.name!r} has license status "
            f"{policy.license_status!r}; collection is blocked."
        )
    if not policy.collection_allowed:
        raise LicenseError(
            f"Source {policy.name!r} is not enabled for collection. "
            "Obtain required credentials/authorization first."
        )

