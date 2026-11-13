from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.collectors.beijing_file_api import (
    CSV_FILE_ID,
    SAFE_REQUEST_URL,
    BeijingFileAPIClient,
    FileAPIResponse,
    assess_download_address,
    parse_download_candidate,
)
from jobinsight.http import HTTPRequestError


MARKER = b"\n__JOBINSIGHT_FILE_API_META__:"


def completed(
    body: bytes,
    status: int = 200,
    content_type: str = "application/json;charset=UTF-8",
    redirect_url: str = "",
) -> subprocess.CompletedProcess[bytes]:
    metadata = f"{status}\t{content_type}\t{len(body)}\t{redirect_url}".encode()
    return subprocess.CompletedProcess(
        args=["curl.exe"], returncode=0, stdout=body + MARKER + metadata, stderr=b""
    )


class BeijingFileAPIClientTests(unittest.TestCase):
    def test_request_uses_only_approved_id_and_does_not_follow_redirects(self) -> None:
        observed: dict[str, object] = {}

        def runner(args, **kwargs):
            observed["args"] = args
            observed["input"] = kwargs["input"]
            return completed(b'{"id":"x"}')

        secret = "mock-sensitive-key"
        response = BeijingFileAPIClient(secret, runner=runner).request_once()
        self.assertEqual(response.status, 200)
        self.assertNotIn(secret, " ".join(observed["args"]))
        self.assertIn(secret.encode(), observed["input"])
        self.assertNotIn(b"location", observed["input"].lower())
        self.assertIn(CSV_FILE_ID.encode(), observed["input"])
        with self.assertRaises(ValueError):
            BeijingFileAPIClient(secret, runner=runner).request_once("another-id")

    def test_documented_response_fields_are_parsed(self) -> None:
        payload = {
            "id": CSV_FILE_ID,
            "name": "jobs.csv",
            "update": "2025-12-01",
            "address": "https://data.beijing.gov.cn/files/jobs.csv",
        }
        response = FileAPIResponse(
            200, "application/json", 10, None, json.dumps(payload, ensure_ascii=False)
        )
        candidate = parse_download_candidate(response)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.file_id, CSV_FILE_ID)
        self.assertEqual(candidate.updated_at, "2025-12-01")
        self.assertEqual(assess_download_address(candidate), (True, "official HTTPS CSV address"))

    def test_actual_update_date_variant_is_parsed(self) -> None:
        response = FileAPIResponse(
            200,
            "text/html;charset=UTF-8",
            100,
            None,
            json.dumps(
                {
                    "code": "0",
                    "result": {
                        "id": CSV_FILE_ID[:32],
                        "name": "市人力社保局-单位招聘岗位信息数据",
                        "update_date": "2025-12-01 12:25:00",
                        "address": "https://data.beijing.gov.cn/docs/jobs.csv",
                    },
                },
                ensure_ascii=False,
            ),
        )
        candidate = parse_download_candidate(response)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.updated_at, "2025-12-01 12:25:00")

    def test_untrusted_or_non_csv_address_is_rejected(self) -> None:
        response = FileAPIResponse(
            200,
            "application/json",
            10,
            None,
            '{"name":"jobs.csv","address":"https://example.com/jobs.csv"}',
        )
        candidate = parse_download_candidate(response)
        self.assertIsNotNone(candidate)
        trusted, reason = assess_download_address(candidate)
        self.assertFalse(trusted)
        self.assertIn("outside", reason)

    def test_http_error_is_safe_and_typed(self) -> None:
        client = BeijingFileAPIClient(
            "mock-sensitive-key", runner=lambda args, **kwargs: completed(b"denied", 403, "text/plain")
        )
        with self.assertRaises(HTTPRequestError) as context:
            client.request_once()
        self.assertEqual(context.exception.status_code, 403)
        self.assertNotIn("mock-sensitive-key", str(context.exception))
        self.assertIn("{userKey}", str(context.exception))

    def test_safe_request_url_never_contains_a_real_key(self) -> None:
        self.assertIn(CSV_FILE_ID, SAFE_REQUEST_URL)
        self.assertIn("{userKey}", SAFE_REQUEST_URL)


if __name__ == "__main__":
    unittest.main()
