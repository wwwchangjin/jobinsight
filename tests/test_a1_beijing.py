from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.collectors.beijing_open_data import BeijingOpenDataClient, CONTENT_ID
from jobinsight.config import ConfigurationError, get_beijing_user_key, load_project_env
from jobinsight.http import CurlHTTPClient, HTTPRequestError
from jobinsight.security import redact_secret


MARKER = b"\n__JOBINSIGHT_HTTP_STATUS__:"


def completed(body: bytes, status: int, returncode: int = 0):
    return subprocess.CompletedProcess(
        args=["curl.exe"],
        returncode=returncode,
        stdout=body + MARKER + str(status).encode("ascii"),
        stderr=b"",
    )


class DotEnvTests(unittest.TestCase):
    def test_dotenv_successfully_loads_mock_key(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / ".env"
            path.write_text("BEIJING_OPEN_DATA_USER_KEY=mock-test-key\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                load_project_env(path, override=True)
                self.assertEqual(os.getenv("BEIJING_OPEN_DATA_USER_KEY"), "mock-test-key")
                self.assertEqual(get_beijing_user_key(), "mock-test-key")

    def test_missing_dotenv_has_safe_message(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing.env"
            with patch.dict(os.environ, {}, clear=True):
                load_project_env(missing, override=True)
                with self.assertRaises(ConfigurationError) as context:
                    get_beijing_user_key()
                self.assertIn("BEIJING_OPEN_DATA_USER_KEY is missing", str(context.exception))


class SecretSafetyTests(unittest.TestCase):
    def test_redacts_raw_and_url_encoded_key(self) -> None:
        secret = "mock/key+value"
        text = f"raw={secret}&encoded={quote(secret, safe='')}"
        redacted = redact_secret(text, secret)
        self.assertNotIn(secret, redacted)
        self.assertNotIn(quote(secret, safe=""), redacted)

    def test_key_is_not_in_curl_command_or_result_url(self) -> None:
        secret = "mock-sensitive-key"
        observed: dict[str, object] = {}

        def runner(args, **kwargs):
            observed["args"] = args
            observed["input"] = kwargs["input"]
            return completed(b'{"data": []}', 200)

        client = BeijingOpenDataClient(secret, CurlHTTPClient(runner=runner))
        result = client.request_page(1, 10)
        self.assertNotIn(secret, " ".join(observed["args"]))
        self.assertIn(secret.encode("utf-8"), observed["input"])
        self.assertNotIn(secret, result.url)
        self.assertIn("{userKey}", result.url)


class BeijingHTTPTests(unittest.TestCase):
    def _client_for(self, body: bytes, status: int) -> BeijingOpenDataClient:
        return BeijingOpenDataClient(
            "mock-key",
            CurlHTTPClient(runner=lambda args, **kwargs: completed(body, status)),
        )

    def test_json_response_is_parsed(self) -> None:
        payload = {"data": [{"招聘岗位id": "1", "文化程度": "本科"}], "total": 1}
        client = self._client_for(json.dumps(payload, ensure_ascii=False).encode(), 200)
        result = client.request_page(1, 10)
        self.assertEqual(result.status, 200)
        self.assertEqual(result.payload, payload)

    def test_a1_limit_is_enforced(self) -> None:
        client = self._client_for(b"{}", 200)
        with self.assertRaises(ValueError):
            client.request_page(1, 11)

    def test_invalid_json(self) -> None:
        client = self._client_for(b"<html>not json</html>", 200)
        with self.assertRaises(HTTPRequestError) as context:
            client.request_page()
        self.assertEqual(context.exception.error_type, "invalid_json")
        self.assertEqual(context.exception.status_code, 200)

    def test_http_errors_are_typed_and_safe(self) -> None:
        for status in (401, 403, 404, 429, 500, 503):
            with self.subTest(status=status):
                client = self._client_for(b'{"error":"failed"}', status)
                with self.assertRaises(HTTPRequestError) as context:
                    client.request_page()
                error = context.exception
                self.assertEqual(error.status_code, status)
                self.assertEqual(error.error_type, "http_status")
                self.assertNotIn("mock-key", str(error))

    def test_safe_url_contains_documented_parameters(self) -> None:
        safe = BeijingOpenDataClient.safe_request_url(1, 10)
        self.assertIn(CONTENT_ID, safe)
        self.assertIn("currentPage=1", safe)
        self.assertIn("pageSize=10", safe)
        self.assertNotIn("mock-key", safe)


if __name__ == "__main__":
    unittest.main()
