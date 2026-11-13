from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.llm.deepseek_client import (  # noqa: E402
    DeepSeekAPIError,
    DeepSeekClient,
    MissingAPIKeyError,
)


class FakeResponse:
    def __init__(self, status_code: int, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class DeepSeekClientTests(unittest.TestCase):
    def test_missing_api_key_has_friendly_error(self) -> None:
        with self.assertRaisesRegex(MissingAPIKeyError, "DEEPSEEK_API_KEY"):
            DeepSeekClient(api_key=" ")

    def test_successful_json_chat_parses_content_and_usage(self) -> None:
        session = mock.Mock()
        session.post.return_value = FakeResponse(
            200,
            {
                "id": "request-1",
                "model": "deepseek-chat",
                "choices": [{"message": {"content": '{"ok":true}'}}],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                },
            },
        )
        client = DeepSeekClient(api_key="test-secret", session=session, sleep=lambda _: None)
        result = client.chat_json([{"role": "user", "content": "return json"}])
        self.assertEqual(result.content, '{"ok":true}')
        self.assertEqual(result.usage.total_tokens, 25)
        request = session.post.call_args
        self.assertEqual(request.kwargs["json"]["response_format"], {"type": "json_object"})
        self.assertEqual(request.kwargs["timeout"], 60)

    def test_retryable_http_error_is_retried_a_limited_number(self) -> None:
        session = mock.Mock()
        session.post.side_effect = [
            FakeResponse(503, {"error": {"message": "busy"}}),
            FakeResponse(
                200,
                {
                    "choices": [{"message": {"content": "{}"}}],
                    "usage": {},
                },
            ),
        ]
        sleeps: list[float] = []
        client = DeepSeekClient(
            api_key="test-secret",
            session=session,
            max_retries=1,
            sleep=sleeps.append,
        )
        self.assertEqual(client.chat_json([{"role": "user", "content": "json"}]).content, "{}")
        self.assertEqual(session.post.call_count, 2)
        self.assertEqual(sleeps, [0.5])

    def test_network_failure_returns_clear_error(self) -> None:
        session = mock.Mock()
        session.post.side_effect = requests.Timeout("do not expose internals")
        client = DeepSeekClient(
            api_key="test-secret", session=session, max_retries=1, sleep=lambda _: None
        )
        with self.assertRaisesRegex(DeepSeekAPIError, "DeepSeek request failed: Timeout"):
            client.chat_json([{"role": "user", "content": "json"}])
        self.assertEqual(session.post.call_count, 2)

    def test_api_error_redacts_key(self) -> None:
        session = mock.Mock()
        session.post.return_value = FakeResponse(
            401,
            {"error": {"message": "bad key test-secret"}},
        )
        client = DeepSeekClient(api_key="test-secret", session=session)
        with self.assertRaises(DeepSeekAPIError) as raised:
            client.chat_json([{"role": "user", "content": "json"}])
        self.assertNotIn("test-secret", str(raised.exception))
        self.assertIn("[redacted]", str(raised.exception))

    def test_empty_success_content_is_an_error(self) -> None:
        session = mock.Mock()
        session.post.return_value = FakeResponse(
            200,
            {"choices": [{"message": {"content": "   "}}]},
        )
        client = DeepSeekClient(
            api_key="test-secret", session=session, max_retries=0, sleep=lambda _: None
        )
        with self.assertRaisesRegex(DeepSeekAPIError, "empty JSON content"):
            client.chat_json([{"role": "user", "content": "json"}])


if __name__ == "__main__":
    unittest.main()
