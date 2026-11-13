from __future__ import annotations

import sys
import unittest
import tempfile
from pathlib import Path
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.http import HTTPClient, HTTPRequestError
from jobinsight.collectors.gugudata import GuGuDataDemoCollector
from jobinsight.db import Database
from jobinsight.pipeline import run_collection


class HTTPFailureTests(unittest.TestCase):
    def test_network_failure_is_wrapped(self) -> None:
        def failing_opener(request, timeout):
            raise URLError("offline")

        client = HTTPClient(opener=failing_opener)
        with self.assertRaises(HTTPRequestError) as context:
            client.get_json("https://api.example.test/jobs")
        self.assertEqual(context.exception.error_type, "network")
        self.assertIn("https://api.example.test/jobs", str(context.exception))

    def test_invalid_json_is_wrapped(self) -> None:
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"not json"

            def getcode(self):
                return 200

            def geturl(self):
                return "https://api.example.test/jobs"

        client = HTTPClient(opener=lambda request, timeout: FakeResponse())
        with self.assertRaises(HTTPRequestError) as context:
            client.get_json("https://api.example.test/jobs")
        self.assertIn("invalid JSON", str(context.exception))

    def test_failed_api_run_is_recorded(self) -> None:
        class FailingClient:
            def get_json(self, url):
                raise HTTPRequestError("simulated timeout")

        with tempfile.TemporaryDirectory() as temporary:
            database = Database(Path(temporary) / "failed.db")
            with self.assertRaises(HTTPRequestError):
                run_collection(GuGuDataDemoCollector(client=FailingClient()), database)
            with database.connect() as connection:
                row = connection.execute(
                    "SELECT status, error_message FROM collection_runs"
                ).fetchone()
                self.assertEqual(row["status"], "failed")
                self.assertIn("simulated timeout", row["error_message"])


if __name__ == "__main__":
    unittest.main()

