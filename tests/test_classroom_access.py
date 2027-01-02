"""Classroom traffic must not reach APIs or static paths without a classroom session."""

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from jobinsight.db import Database
from scripts.classroom_access import protect, verify


class ClassroomAccessTests(unittest.TestCase):
    def test_unrelated_catalog_is_rejected_even_when_renamed(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "classroom.db"
            Database(path).initialize()
            with self.assertRaises(SystemExit):
                verify(path)

    def test_gate_and_credential_isolation(self):
        app = FastAPI()
        with self.assertRaises(SystemExit):
            protect(app, "")
        protect(app, "samplecode123")

        @app.get("/api/jobs")
        def jobs():
            return {"total": 1}

        with TestClient(app, base_url="https://testserver") as client:
            self.assertIn("课堂访问码", client.get("/").text)
            for url in ("/api/jobs", "/assets/app.js", "/openapi.json", "/docs"):
                self.assertEqual(client.get(url).status_code, 401)
            self.assertEqual(client.post("/classroom/enter", data={"code": "bad"}).status_code, 403)
            result = client.post("/classroom/enter", data={"code": "samplecode123"}, follow_redirects=False)
            self.assertEqual(result.status_code, 303)
            cookie = result.headers["set-cookie"]
            for part in ("Secure", "HttpOnly", "__Host-ji-class", "SameSite=lax"):
                self.assertIn(part, cookie)
            self.assertNotIn("samplecode123", cookie)
            self.assertEqual(client.get("/api/jobs").json(), {"total": 1})
            self.assertEqual(client.post("/api/studio/agent").status_code, 403)
            self.assertEqual(client.get("/api/jobs", headers={"X-DeepSeek-API-Key": "test"}).status_code, 403)
            client.cookies.clear()
            self.assertEqual(client.get("/api/jobs").status_code, 401)
