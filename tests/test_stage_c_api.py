from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.api.app import create_app  # noqa: E402
from scripts.build_stage_c_demo import build_demo  # noqa: E402


class StageCAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.database_path = Path(cls.temporary.name) / "api.db"
        build_demo(cls.database_path)
        cls.client = TestClient(create_app(cls.database_path))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()
        cls.temporary.cleanup()

    def test_health_identifies_synthetic_demo(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["dataset_type"], "synthetic_demo")
        self.assertTrue(response.json()["is_demo"])

    def test_jobs_search_and_detail(self) -> None:
        jobs = self.client.get("/api/jobs")
        self.assertEqual(jobs.status_code, 200)
        self.assertEqual(jobs.json()["total"], 8)
        self.assertTrue(all(item["dataset_type"] == "synthetic_demo" for item in jobs.json()["items"]))

        searched = self.client.get("/api/jobs", params={"search": "会计"})
        self.assertEqual(searched.json()["total"], 1)
        job_id = searched.json()["items"][0]["job_id"]
        detail = self.client.get(f"/api/jobs/{job_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["extraction_status"], "success")
        self.assertIn("Excel", detail.json()["professional_skills"])
        self.assertTrue(detail.json()["job_description"])

    def test_missing_job_is_404(self) -> None:
        response = self.client.get("/api/jobs/not-present")
        self.assertEqual(response.status_code, 404)

    def test_overview_is_queried_from_database(self) -> None:
        response = self.client.get("/api/analytics/overview")
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["total_jobs"], 8)
        self.assertEqual(data["full_jd"], 8)
        self.assertEqual(data["extracted_jobs"], 8)
        self.assertEqual(data["occupation_count"], 8)

    def test_all_distribution_endpoints_return_database_data(self) -> None:
        for endpoint in ("skills", "education", "experience", "occupations"):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(f"/api/analytics/{endpoint}")
                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertEqual(payload["dataset_type"], "synthetic_demo")
                self.assertGreater(len(payload["data"]), 0)
        skills = self.client.get("/api/analytics/skills").json()["data"]
        excel = next(item for item in skills if item["label"] == "Excel")
        self.assertEqual(excel["count"], 3)


if __name__ == "__main__":
    unittest.main()
