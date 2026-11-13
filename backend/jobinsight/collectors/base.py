from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from jobinsight.http import HTTPRequestError
from jobinsight.models import JobRecord, SourcePolicy
from jobinsight.policy import assert_collectable


class CollectorError(RuntimeError):
    pass


@dataclass(slots=True)
class CollectionPage:
    page_number: int
    request_url: str
    http_status: int
    raw_response: dict[str, Any]
    records: list[dict[str, Any]]
    has_next: bool


class Collector(ABC):
    policy: SourcePolicy

    def check_license(self) -> None:
        assert_collectable(self.policy)

    @abstractmethod
    def request_page(self, page_number: int) -> CollectionPage:
        """Request and parse one page without persisting it."""

    @abstractmethod
    def normalize(self, raw_record: dict[str, Any]) -> JobRecord:
        """Map a source record to the common multi-occupation schema."""

    @abstractmethod
    def source_record_id(self, raw_record: dict[str, Any]) -> str:
        """Return the source's stable record identifier."""

    def pages(self, max_pages: int | None = None):
        self.check_license()
        page_number = 1
        while max_pages is None or page_number <= max_pages:
            page = self.request_page(page_number)
            yield page
            if not page.has_next:
                break
            page_number += 1


__all__ = [
    "CollectionPage",
    "Collector",
    "CollectorError",
    "HTTPRequestError",
]

