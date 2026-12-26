"""End-to-end API tests using only synthetic jobs and in-memory provider stubs."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from jobinsight.api.app import create_app
from jobinsight.career.search import build_index
from jobinsight.career.store import Store
from jobinsight.db import Database
from scripts.build_stage_c_demo import build_demo


def draft():
    task = dict(title="写入样本", description="创建可复现的导入流程", skillName="SQL",
                priority="HIGH", estimatedHours=2, recommendationBasis="练习查询",
                deliverable="导入脚本", acceptanceCriteria="所有用例通过")
    return dict(title="岗位练习", summary="学习数据处理", recommendationBasis="技能差距",
                phases=[dict(title="实践", description="完成数据项目", tasks=[task])])


class CareerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "fixture.db"
        build_demo(path)
        self.store = Store(Database(path))
        self.calls = []
        self.answer = draft()
        app = create_app(path, planning_client_factory=lambda key: self)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.owner = self.login("one")
        self.other = self.login("two")
        self.job = self.client.get("/api/assessment-jobs").json()[0]
        self.key = {"X-DeepSeek-API-Key": "fixture", **self.owner}

    def chat_json(self, messages, **kwargs):
        self.calls.append(json.loads(messages[-1]["content"]))
        return SimpleNamespace(content=json.dumps(self.answer))

    def login(self, name):
        payload = {"email": name + "@example.org", "password": "fixture-secret"}
        response = self.client.post("/api/auth/register", json=dict(displayName=name, **payload))
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.text)
        login = self.client.post("/api/auth/login", json=payload)
        self.assertEqual(login.status_code, 200)
        return {"Authorization": "Bearer " + login.json()["accessToken"]}

    def assess(self):
        skill = self.job["skills"][0]["name"]
        saved = self.client.put("/api/profile/skills", headers=self.owner, json={"skills": [skill, "js", "ＪＳ"]})
        self.assertEqual(len(saved.json()["skills"]), 2)
        response = self.client.post("/api/assessments", headers=self.owner,
                                    json={"jobId": self.job["id"], "source": self.job["source"]})
        self.assertEqual(response.status_code, 201)
        self.assertIn(skill, response.json()["matchedSkills"])
        return response.json()

    def create_plan(self):
        assessment = self.assess()
        response = self.client.post("/api/career-plans", headers=self.key, json={"assessmentId": assessment["id"]})
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_credentials_session_and_profile(self):
        c = self.client
        self.assertEqual(c.get("/api/profile").status_code, 401)
        invalid = c.post("/api/auth/register", json=dict(email="bad", password="secret"))
        self.assertNotIn("secret", invalid.text)
        self.assertEqual(c.post("/api/auth/login", json=dict(email="one@example.org",
                         password="wrong-secret")).status_code, 401)
        me = c.put("/api/users/me", headers=self.owner, json=dict(displayName="One", phone="13812345678"))
        self.assertEqual(me.json()["phoneMasked"], "****5678")
        self.assertNotIn("13812345678", me.text)
        self.assertTrue(c.get("/api/profile/options", headers=self.owner).json()["roles"])
        c.put("/api/profile", headers=self.owner, json=dict(educationMajor="统计学"))
        self.assertIsNone(c.get("/api/profile", headers=self.other).json()["educationMajor"])
        exp = dict(type="PROJECT", title="样本")
        entry = c.post("/api/profile/experiences", headers=self.owner, json=exp).json()
        path = "/api/profile/experiences/" + entry["id"]
        self.assertEqual(c.put(path, headers=self.other, json=exp).status_code, 404)
        self.assertEqual(c.delete(path, headers=self.other).status_code, 404)
        self.assertEqual(c.put(path, headers=self.owner, json=dict(**exp, current=True,
                         endDate="2025-01-01")).status_code, 422)
        self.assertEqual(c.put(path, headers=self.owner, json=dict(**exp, current=True)).status_code, 200)
        self.assertEqual(c.delete(path, headers=self.owner).status_code, 204)
        self.assertEqual(c.post("/api/auth/logout", headers=self.owner).status_code, 204)
        self.assertEqual(c.get("/api/users/me", headers=self.owner).status_code, 401)

    def test_snapshot_and_source_controls(self):
        c = self.client
        self.assertEqual(c.post("/api/assessments", headers=self.owner,
                         json=dict(jobId=self.job["id"])).status_code, 422)
        detail = c.get("/api/jobs/" + self.job["id"], params={"source": self.job["source"]})
        self.assertTrue(detail.json()["assessable"])
        result = self.assess()
        c.put("/api/profile/skills", headers=self.owner, json=dict(skills=[]))
        self.assertEqual(c.get("/api/assessments/history", headers=self.owner).json()["items"], [result])
        self.assertEqual(c.get("/api/assessments/" + result["id"], headers=self.other).status_code, 404)
        with self.store.catalog.connect() as db:
            db.execute("UPDATE data_sources SET llm_processing_allowed=0")
        self.assertEqual(c.post("/api/career-plans", headers=self.key,
                         json=dict(assessmentId=result["id"])).status_code, 403)
        self.assertFalse(self.calls)
        with self.store.catalog.connect() as db:
            db.execute("UPDATE data_sources SET dataset_type='real_pending_authorization'")
        self.assertEqual(c.get("/api/assessment-jobs").json(), [])
        self.assertEqual(c.get("/api/analytics/skill-demand").json()["jobsWithSkills"], 0)

    def test_revisions_progress_and_failed_generation(self):
        c = self.client
        plan = self.create_plan()
        path = "/api/career-plans/" + plan["id"]
        task = "/api/learning-tasks/" + plan["phases"][0]["tasks"][0]["id"]
        self.assertEqual(c.get(path, headers=self.other).status_code, 404)
        self.assertEqual(c.get(path + "/revisions", headers=self.other).status_code, 404)
        self.assertEqual(c.patch(task, headers=self.other, json=dict(status="COMPLETED")).status_code, 404)
        done = c.patch(task, headers=self.owner, json=dict(status="COMPLETED"))
        self.assertEqual(done.json()["progress"]["percent"], 100)
        self.answer = dict(replacement="建表并导入")
        change = dict(mode="SELECTION", selectedText="写入样本", feedback="明确步骤")
        updated = c.post(path + "/revision", headers=self.key, json=change).json()
        self.assertEqual(updated["status"], "COMPLETED")
        self.assertEqual(updated["phases"][0]["tasks"][0]["title"], "建表并导入")
        self.assertEqual(c.post(path + "/revision", headers=self.key, json=change).status_code, 409)
        full = dict(mode="FULL", feedback="重新设计", selectedText=None)
        self.assertEqual(c.post(path + "/revision", headers=self.key, json=full).status_code, 502)
        self.assertEqual(c.get(path, headers=self.owner).json(), updated)
        self.assertEqual(c.get(path + "/revisions", headers=self.owner).json()["total"], 1)
        self.answer = draft()
        renewed = c.post(path + "/revision", headers=self.key, json=full).json()
        self.assertEqual(renewed["progress"]["percent"], 0)
        self.assertEqual(renewed["revisionNumber"], 2)
        self.assertEqual(self.calls[-1]["history"][0]["feedback"], change["feedback"])
        self.assertEqual(c.patch(task, headers=self.owner, json=dict(status="IN_PROGRESS")).status_code, 404)

    def test_hybrid_index_and_fallback(self):
        c = self.client
        url = "/api/jobs?search=Excel&hybrid=true"
        self.assertEqual(c.get(url).headers["X-Search-Mode"], "keyword-fallback")
        with patch("jobinsight.career.search.embed", side_effect=lambda texts: [[1.] * 1024 for t in texts]):
            self.assertEqual(build_index(self.store), 8)
            response = c.get(url + "&limit=2&offset=1")
            self.assertEqual(response.headers["X-Search-Mode"], "hybrid")
            self.assertEqual(len(response.json()["items"]), 2)
            self.assess()
            refresh = c.post("/api/profile/embeddings/refresh", headers=self.owner)
            self.assertEqual(refresh.json()["stored"], 1)
        with self.store.catalog.connect() as db:
            db.execute("UPDATE data_sources SET display_allowed=0")
        self.assertEqual(c.get(url).json()["total"], 0)
