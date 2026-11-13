from __future__ import annotations

from urllib.parse import quote, urlencode

from jobinsight.http import CurlHTTPClient
from jobinsight.models import HTTPResult


CONTENT_ID = "466e22a6b0314b4298864dcfb1a50803"
API_ROOT = "https://data.beijing.gov.cn/cms/web/api"
DATASET_PAGE = (
    "https://data.beijing.gov.cn/zyml/ajg/srlsbj/"
    f"{CONTENT_ID}.htm"
)


class BeijingOpenDataClient:
    """Credential-safe probe client for the platform's documented API pattern.

    This is intentionally not a Collector yet: the live target returned HTTP 404
    on 2026-11-12, so no genuine JSON record schema was available to implement a
    trustworthy JobRecord mapping.
    """

    def __init__(
        self,
        user_key: str,
        client: CurlHTTPClient | None = None,
    ) -> None:
        if not user_key or not user_key.strip():
            raise ValueError("A non-empty Beijing open-data userKey is required.")
        self._user_key = user_key.strip()
        self._client = client or CurlHTTPClient()

    @staticmethod
    def safe_request_url(current_page: int, page_size: int) -> str:
        query = urlencode({"currentPage": current_page, "pageSize": page_size})
        return f"{API_ROOT}/{{userKey}}/{CONTENT_ID}?{query}"

    def request_page(self, current_page: int = 1, page_size: int = 10) -> HTTPResult:
        if current_page < 1:
            raise ValueError("current_page must be at least 1.")
        if page_size < 1 or page_size > 10:
            raise ValueError("A1 probe page_size must be between 1 and 10.")
        query = urlencode({"currentPage": current_page, "pageSize": page_size})
        actual_url = (
            f"{API_ROOT}/{quote(self._user_key, safe='')}/{CONTENT_ID}?{query}"
        )
        return self._client.get_json(
            actual_url,
            safe_url=self.safe_request_url(current_page, page_size),
            sensitive_values=(self._user_key,),
        )

