"""Integration checks over the built-in loopback data source and temporary SQLite databases."""

from pathlib import Path
import json
import tempfile
from types import SimpleNamespace
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient

from jobinsight.api.app import create_app
from jobinsight.career.store import Store, Problem
from scripts.run_local import verify_demo
from jobinsight.db import Database
from jobinsight.insight import evaluation, evidence, learning, studio
from jobinsight.insight.index import Knowledge
from jobinsight.llm.deepseek_client import TokenUsage

KEY = {"X-DeepSeek-API-Key": "fixture"}
TARGET = {"jobId": "S01-01", "source": "studio_synthetic"}


class Stub:
    def __init__(self):
        self.reply = {}
        self.calls = []

    def chat_json(self, messages, **kwargs):
        content = messages[-1]["content"]
        self.calls.append(content)
        result = self.reply(content) if callable(self.reply) else self.reply
        return SimpleNamespace(content=json.dumps(result), model="fixture", usage=TokenUsage())


def login(c):
    cred = {"email": f"{uuid4().hex}@example.org", "password": "test-only-password"}
    response = c.post("/api/auth/register", json=dict(**cred, displayName="测试用户"))
    if response.status_code != 201:
        raise AssertionError(response.status_code)
    return {"Authorization": "Bearer " + c.post("/api/auth/login", json=cred).json()["accessToken"]}


class InsightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name) / "demo.db"
        studio.build(cls.path)
        cls.model = Stub()
        cls.store = Store(Database(cls.path))
        cls.app = create_app(
            cls.path, planning_client_factory=lambda key: cls.model, career_client_factory=lambda: cls.model
        )
        cls.c = TestClient(cls.app, client=("127.0.0.1", 50000))
        cls.addClassCleanup(cls.c.close)
        cls.owner, cls.other = login(cls.c), login(cls.c)

    def test_openapi_describes_binary_uploads_and_session(self):
        spec = self.c.get("/openapi.json").json()
        paths = spec["paths"]
        self.assertEqual(spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"], "bearer")
        for method, path in [("get", "/api/profile"), ("post", "/api/auth/logout")]:
            op = paths[path][method]
            self.assertEqual(op["security"], [{"HTTPBearer": []}])
            self.assertNotIn("authorization", [p["name"].lower() for p in op.get("parameters", [])])
        for path, method in [("/api/insight/reviews", "get"), ("/api/career/advice", "post")]:
            self.assertCountEqual(paths[path][method]["security"], [{"HTTPBearer": []}, {}])
        self.assertNotIn("security", paths["/api/auth/login"]["post"])
        for path in ["/api/resume/parse/{kind}", "/api/resume/postings/{kind}"]:
            body = paths[path]["post"]["requestBody"]
            self.assertTrue(body["required"])
            self.assertEqual(body["content"]["application/octet-stream"]["schema"]["format"], "binary")

    def test_session_statuses_and_optional_reviews(self):
        self.assertEqual(self.c.get("/api/insight/reviews").status_code, 200)
        for path in ("/api/users/me", "/api/profile/options", "/api/profile", "/api/profile/skills",
                     "/api/profile/experiences", "/api/assessments/history", "/api/career-plans"):
            with self.subTest(path=path):
                error = self.c.get(path)
                self.assertEqual(error.status_code, 401)
                self.assertEqual(error.headers["www-authenticate"], "Bearer")
                self.assertEqual(self.c.get(path, headers=self.owner).status_code, 200)
        self.assertEqual(self.c.get("/api/insight/reviews", headers={"Authorization": "invalid"}).status_code, 401)

    def test_recent_full_descriptions_filter_before_pagination(self):
        with Database(self.path).connect() as db:
            expected = [row[0] for row in db.execute(
                "SELECT j.job_id FROM jobs j JOIN cleaned_job_descriptions c ON c.job_id=j.job_id "
                "AND c.source=j.source WHERE j.detail_status='full_jd' AND c.cleaning_status='clean' "
                "AND length(trim(c.cleaned_jd))>0 ORDER BY j.id DESC"
            )]
        self.assertTrue(expected)
        page = self.c.get("/api/jobs?sort=recent&full_only=true&limit=4&offset=3").json()
        self.assertEqual(page["total"], len(expected))
        self.assertEqual([row["job_id"] for row in page["items"]], expected[3:7])

    def setUp(self):
        self.model.calls.clear()
        self.model.reply = {}

    def ask(self, question, **options):
        answer = self.c.post("/api/insight/ask", json=dict(question=question, **options), headers=KEY)
        self.assertEqual(answer.status_code, 200)
        return answer.json()

    def assess(self):
        response = self.c.post(
            "/api/assessments",
            headers=self.owner,
            json=dict(**TARGET, resumeSkills=["Python", "python3", "团队合作", "MySQL", "Git"]),
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_demo_never_overwrites(self):
        original = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            studio.build(self.path)
        self.assertEqual(self.path.read_bytes(), original)

    def test_launcher_rejects_missing_or_mixed_database(self):
        verify_demo(self.path)
        scratch = self.path.with_name("mixed.db")
        with self.assertRaises(SystemExit):
            verify_demo(scratch)
        self.assertFalse(scratch.exists())
        scratch.write_bytes(self.path.read_bytes())
        with Database(scratch).connect() as db:
            db.execute("UPDATE data_sources SET dataset_type='restricted' WHERE name='studio_synthetic'")
        original = scratch.read_bytes()
        with self.assertRaises(SystemExit):
            verify_demo(scratch)
        self.assertEqual(original, scratch.read_bytes())

    def test_market_denominators_and_lift(self):
        market = self.c.get("/api/insight/market").json()
        self.assertEqual(
            [market[key] for key in ("total", "full", "clean", "assessable", "monthly")], [64, 56, 55, 55, 53]
        )
        self.assertEqual(sum(r["count"] for r in market["demand"]), market["pairs"])
        self.assertEqual(market["mid"], 15000)
        combo = self.c.get("/api/insight/associations", params={"skill": "Python3"}).json()
        self.assertEqual(combo["selected"], "python")
        self.assertEqual(combo["total"], market["assessable"])
        for pair in combo["related"]:
            n = sum(pair["key"] in job["keys"] for job in combo["jobs"])
            self.assertEqual(pair["count"], n)
            self.assertEqual(pair["conditional"], round(n * 100 / combo["count"], 1))
            self.assertEqual(pair["lift"], round(n * combo["total"] / (combo["count"] * pair["total"]), 2))
        self.assertEqual(self.c.get("/api/insight/market", params={"city": "不存在"}).json()["total"], 0)

    def test_ask_counts_full_filtered_set_before_limiting_citations(self):
        result = self.ask("哪些岗位同时要求 Python 和 MySQL？", limit=1)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["matched"], 2)
        self.assertEqual(len(result["citations"]), 1)
        self.assertTrue({"Python", "MySQL"}.issubset(result["citations"][0]["skills"]))
        self.assertIn("rrf", result["citations"][0]["metrics"])
        pay = self.ask("不同城市的月薪中位数怎么样？", limit=1)
        self.assertEqual(pay["matched"], 53)
        self.assertIn("15,000", pay["answer"])
        self.assertTrue(self.ask("软件开发最常见的技能有哪些？")["learning"])
        self.assertEqual(self.ask("哪些岗位要求 Python 或者 MySQL？")["status"], "answered")

    def test_numeric_filters_compare_only_usable_monthly_intervals(self):
        for question in ("月薪15000以上的岗位", "哪些岗位月薪至少 15K？", "月薪 1.5 万元以上的岗位"):
            result = self.ask(question)
            self.assertEqual(result["matched"], 16, question)
            self.assertIn("下限 ≥ 15,000", result["criteria"])
            self.assertTrue(all(c["job"]["period"] == "month" for c in result["citations"]))
        combined = self.ask("我有两年工作经验，上海有哪些月薪1.5万以上的岗位？")
        self.assertEqual(combined["matched"], 1)
        self.assertEqual(combined["citations"][0]["job"]["id"], "S01-01")
        varied = self.ask("月薪至少 15k，有2年经验的岗位")
        self.assertEqual(varied["matched"], 6)
        self.assertEqual(sum(row["value"] for row in varied["points"]), varied["matched"])
        self.assertGreater(len(varied["points"]), 4)
        for row in varied["points"]:
            self.assertIn(f"{row['label']} {row['value']} 个", varied["answer"])
        self.assertEqual(self.ask("我有本科文凭，两年工作经验，月薪15000以上的职位")["matched"], 6)
        self.assertIn("中点", self.ask("月薪12-18K的岗位")["criteria"])
        self.assertEqual(self.ask("月薪不超过1万的岗位")["matched"], 3)
        for query in (
            "年薪 30 万的岗位",
            "日薪 350 元的岗位",
            "月薪 22-10K",
            "月薪至少10K以下",
            "月薪10K以上和月薪12K以下",
            "80年经验的岗位",
        ):
            self.assertEqual(self.ask(query)["status"], "insufficient", query)

    def test_retrieval_benchmark_does_not_return_labels(self):
        # Create a separate, fabricated reference artifact. Never open any personal job data.
        docs = [dict(job, source="boss_zhipin") for job in evidence.load_jobs(self.store.catalog)]
        with tempfile.TemporaryDirectory() as tmp:
            test_root = Path(tmp)
            path = test_root / "reports/stage_report1_comparison/evaluation_records.jsonl"
            path.parent.mkdir(parents=True)
            examples = [
                dict(
                    job_id="S01-01",
                    ground_truth=dict(professional_skills="FastAPI；Git；Python；secret-unused"),
                ),
                dict(job_id="S01-02", ground_truth=dict(professional_skills="skippedtermneverincollection")),
                dict(job_id="unavailable", ground_truth=dict(professional_skills="shouldneverappear")),
            ]
            path.write_text("\n".join(json.dumps(r) for r in examples), encoding="utf-8")
            report = evaluation.retrieval_check(docs, Knowledge(self.store.private), test_root)
            self.assertEqual((report["mode"], report["count"], report["candidates"]), ("annotated", 2, 64))
            self.assertFalse(report["items"])
            self.assertTrue(all(m["hit5"] <= 1 for m in report["methods"]))
            self.assertNotIn("S01-01", json.dumps(report))
            self.assertNotIn("FastAPI", json.dumps(report))
            self.assertNotIn("secret", json.dumps(report))
            path.write_text("invalid", encoding="utf-8")
            self.assertIsNone(evaluation.retrieval_check(docs, Knowledge(self.store.private), test_root))

    def test_unknown_questions_do_not_send_or_log(self):
        for query in (
            "火星上有哪些工作？",
            "预测明年薪资趋势",
            "邮箱 example@example.invalid",
            "哪些岗位不需要 Java？",
            "无关星球的 PHP 全栈岗位",
        ):
            result = self.ask(query, useLLM=True)
            self.assertEqual(result["status"], "insufficient", query)
            self.assertFalse(result["citations"])
        self.assertFalse(self.model.calls)

    def test_llm_quote_validation(self):
        text = "哪些岗位要求 Python？"

        def quote(content):
            return {
                "points": [{"ref": 1, "topic": "技能", "quote": json.loads(content)["passages"]["1"][:14]}]
            }

        self.model.reply = quote
        result = self.ask(text, useLLM=True)
        self.assertEqual(result["aiStatus"], "success")
        self.assertIn(result["highlights"][0]["quote"], result["citations"][0]["quote"])
        self.model.reply = {"points": [{"ref": 1, "topic": "条件", "quote": "凭空编造毫无依据的待遇"}]}
        result = self.ask(text, useLLM=True)
        self.assertEqual(result["aiStatus"], "ungrounded")
        self.assertFalse(result["highlights"])
        self.assertTrue(result["citations"])
        self.assertNotIn("凭空编造", json.dumps(result, ensure_ascii=False))

    def test_index_reuses_cached_rows_and_invalidates_on_edit_and_removal(self):
        catalog = evidence.load_jobs(self.store.catalog)
        index = Knowledge(self.store.private)
        initial = index.snapshot(catalog)
        self.assertIs(initial, index.snapshot(catalog))
        cache = Knowledge(self.store.private).snapshot(catalog)
        self.assertEqual(cache.signature, initial.signature)
        self.assertEqual(cache.counts, initial.counts)
        catalog[1]["description"] = "新的示例字段"
        next_index = index.snapshot(catalog[:-1])
        self.assertNotEqual(next_index.signature, initial.signature)
        self.assertNotEqual(next_index.counts[1], initial.counts[1])
        with self.store.private.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM local_vectors").fetchone()[0], 63)
            self.assertNotIn(
                "新的示例字段", "".join(r[0] for r in db.execute("SELECT frequencies FROM local_vectors"))
            )
        index.snapshot(evidence.load_jobs(self.store.catalog))

    def test_unauthorized_sources_never_reach_model_or_search(self):
        scenario = self.assess()
        try:
            with self.store.catalog.connect() as db:
                db.execute("UPDATE data_sources SET llm_processing_allowed=0")
            self.assertEqual(self.ask("哪些岗位要求 Python？", useLLM=True)["aiStatus"], "restricted")
            response = self.c.post(
                "/api/career/advice",
                json=dict(occupation="软件开发", user_skills=["Git"], generate_ai_advice=True),
            )
            self.assertEqual(response.json()["data"]["ai_advice_status"], "unavailable")
            self.assertEqual(
                self.c.post(
                    "/api/career-plans", headers={**KEY, **self.owner}, json={"assessmentId": scenario["id"]}
                ).status_code,
                403,
            )
            self.assertFalse(self.model.calls)
            with self.store.catalog.connect() as db:
                db.execute("UPDATE data_sources SET display_allowed=0")
            self.assertEqual(self.ask("哪些岗位要求 Python？")["status"], "insufficient")
            self.assertEqual(self.c.get("/api/insight/reviews").json()["total"], 0)
            self.assertEqual(
                self.c.post("/api/resume/match", json=dict(**TARGET, skills=["Python"])).status_code, 404
            )
        finally:
            with self.store.catalog.connect() as db:
                db.execute("UPDATE data_sources SET display_allowed=1, llm_processing_allowed=1")

    def test_catalog_links_and_fallback(self):
        rows = learning.catalog()
        self.assertEqual(len(rows), len({r["url"] for r in rows}))
        self.assertTrue(learning.resources("CI/CD")[0]["url"].startswith("https://docs.github.com/"))
        self.assertNotIn("GitHub Actions", str(learning.resources("C")))
        self.assertNotIn("MySQL", str(learning.resources("PostgreSQL")))
        self.assertTrue(all(row["title"] and row["publisher"] and row["kind"] for row in rows))
        available = self.c.get("/api/insight/market").json()["demand"]
        for skill in available:
            self.assertNotEqual(learning.resources(skill["name"])[0]["kind"], "搜索", skill)
        data = self.c.post(
            "/api/learning/resources",
            json={
                "skills": ["Git", "Docker", "K8s", "陌生技能&X", "email@example.org", "javascript:alert(1)"]
            },
        ).json()
        for skill in ("Git", "Docker"):
            self.assertTrue(
                any(r["url"].startswith("https://www.bilibili.com/video/BV") for r in data[skill])
            )
            self.assertEqual(len(data[skill]), 2)
        self.assertIn("kubernetes.io", data["K8s"][0]["url"])
        self.assertEqual(data["陌生技能&X"][0]["kind"], "搜索")
        query = urlsplit(data["陌生技能&X"][0]["url"]).query
        self.assertEqual(parse_qs(query), {"keyword": ["陌生技能&X 教程"]})
        self.assertFalse(data["email@example.org"])
        self.assertFalse(data["javascript:alert(1)"])

    def test_library_search_paging_and_long_tail_links(self):
        def browse(**query):
            response = self.c.post("/api/learning/library", json=query)
            self.assertEqual(response.status_code, 200)
            return response.json()

        all_rows = browse(limit=8)
        self.assertEqual(all_rows["counts"]["all"], len(learning.catalog()))
        self.assertEqual(len(all_rows["items"]), 8)
        self.assertFalse(
            {r["url"] for r in all_rows["items"]} & {r["url"] for r in browse(limit=8, offset=8)["items"]}
        )
        self.assertTrue(all("skills" not in item for item in all_rows["items"]))
        videos = browse(query="B站", channel="videos", limit=30)
        self.assertTrue(len(videos["items"]) >= 10)
        self.assertTrue(all(urlsplit(row["url"]).netloc == "www.bilibili.com" for row in videos["items"]))
        self.assertEqual(len(browse(query="普通话", channel="courses")["items"]), 1)
        self.assertTrue(browse(query="机电设备", channel="courses")["items"])
        self.assertFalse(browse(query="普通话", channel="videos")["fallback"])
        self.assertEqual(browse(query="JS")["items"], browse(query="JavaScript")["items"])
        self.assertNotIn("JavaScript", str(browse(query="Java")))
        self.assertFalse(browse(query="example@example.invalid")["fallback"])
        self.assertFalse(browse(query="电话 138 1234 5678")["fallback"])
        self.assertFalse(browse(query="微信号 demo_test")["fallback"])
        self.assertEqual(browse(query="未收录技能")["fallback"][0]["kind"], "搜索")
        self.assertFalse(self.model.calls)
        self.assertEqual(self.c.post("/api/learning/library", json={"limit": 31}).status_code, 422)

    def test_private_skill_cannot_be_sent_to_advice_model(self):
        for value in ("student@example.invalid", "138 1234 5678", "sk-123456789"):
            body = dict(occupation="软件开发", user_skills=[value], generate_ai_advice=True)
            res = self.c.post("/api/career/advice", json=body, headers=KEY)
            self.assertEqual(res.status_code, 422)
            self.assertNotIn(value, res.text)
        self.assertFalse(self.model.calls)

    def test_remote_server_key_advice_requires_login(self):
        body = dict(occupation="软件开发", user_skills=["Git"], generate_ai_advice=True)
        remote = {"X-Forwarded-For": "203.0.113.9"}
        blocked = self.c.post("/api/career/advice", json=body, headers=remote)
        self.assertEqual(blocked.status_code, 200)
        self.assertEqual(blocked.json()["data"]["ai_advice_status"], "unavailable")
        self.assertIn("登录", blocked.json()["data"]["ai_error"])
        self.assertFalse(self.model.calls)
        authed = self.c.post("/api/career/advice", json=body, headers={**remote, **self.owner})
        self.assertNotEqual(authed.json()["data"]["ai_advice_status"], "unavailable")
        self.assertTrue(self.model.calls)

    def test_planning_context_redacts_private_contacts(self):
        self.model.calls.clear()
        exp = dict(
            type="PROJECT",
            title="联系我 13812345678",
            organization="示例组织",
            roleTitle="开发",
            description="邮箱 private@example.invalid，项目主页 https://example.invalid/demo",
        )
        self.c.post("/api/profile/experiences", headers=self.owner, json=exp)
        task = dict(
            title="练习",
            description="完成练习",
            skillName="Docker",
            priority="HIGH",
            estimatedHours=3,
            recommendationBasis="技能差距",
            deliverable="练习结果",
            acceptanceCriteria="标准检验",
        )
        self.model.reply = dict(
            title="计划",
            summary="说明",
            recommendationBasis="依据",
            phases=[dict(title="阶段", description="说明", tasks=[task])],
        )
        response = self.c.post(
            "/api/career-plans",
            json={"assessmentId": self.assess()["id"]},
            headers={**KEY, **self.owner},
        )
        self.assertEqual(response.status_code, 201)
        sent = "\n".join(self.model.calls)
        for value in ("13812345678", "private@example.invalid", "https://example.invalid/demo"):
            self.assertNotIn(value, sent)
        self.assertIn("已隐藏", sent)

    def test_career_priority_links_come_from_catalog(self):
        self.model.reply = dict(
            summary="先补足版本管理能力。",
            learning_priorities=[dict(skill="Git", reason="岗位中出现版本管理要求")],
            learning_steps=[dict(step=1, action="创建分支并合并")],
            practice_project="完成协作仓库",
        )
        body = dict(occupation="软件开发", user_skills=["SQL"], generate_ai_advice=True)
        result = self.c.post("/api/career/advice", json=body).json()["data"]
        self.assertEqual(result["ai_advice_status"], "success", result.get("ai_error"))
        self.assertEqual(result["learning_resources"]["Git"], learning.resources("Git"))
        self.model.reply["learning_steps"][0]["action"] = "访问 www.example.invalid 获取练习"
        blocked = self.c.post("/api/career/advice", json=body).json()["data"]
        self.assertEqual(blocked["ai_advice_status"], "failed")
        self.assertIsNone(blocked["ai_advice"])
        self.assertNotIn("www.example.invalid", str(blocked))
        self.assertTrue(blocked["local_practice"])
        self.model.reply["learning_steps"][0]["action"] = "创建分支并合并"
        self.model.reply["learning_priorities"][0]["skill"] = "虚构课程"
        failed = self.c.post("/api/career/advice", json=body).json()["data"]
        self.assertEqual(failed["ai_advice_status"], "failed")
        self.assertTrue(failed["learning_resources"]["Git"])
        self.assertEqual(len(failed["local_practice"]), 3)
        practice = failed["local_practice"]
        self.assertTrue(all(s["skill"] in failed["unmatched_required_skills"] for s in practice))
        self.assertTrue(all(s["check"] and s["deliverable"] and s["action"] for s in practice))
        self.assertEqual([s["jobs"] for s in practice], sorted((s["jobs"] for s in practice), reverse=True))
        self.assertEqual(
            self.c.post(
                "/api/career/advice", json=body, headers={"X-DeepSeek-API-Key": "secret=invalid"}
            ).status_code,
            400,
        )
        self.model.reply["learning_priorities"][0]["skill"] = "Git"
        personal = self.c.post("/api/career/advice", json=body, headers=KEY)
        self.assertEqual(personal.json()["data"]["ai_advice_status"], "success")
        self.assertNotIn("secret=invalid", str(self.model.calls))

    def test_resume_snapshot_and_paced_plan_isolation(self):
        snapshot = self.assess()
        self.assertEqual(snapshot["coverage"], 63.6)
        self.assertEqual(snapshot["inputSource"], "resume")
        self.assertEqual(len(snapshot["inputSkills"]), 4)
        self.assertNotIn("years", snapshot)
        self.assertFalse(self.c.get("/api/profile/skills", headers=self.owner).json()["skills"])
        body = {"assessmentId": snapshot["id"], "weeklyHours": 3}
        path = "/api/career-plans/local"
        self.assertEqual(self.c.post(path, json=body, headers=self.other).status_code, 404)
        for value in (2, 21, 3.5, True):
            self.assertEqual(
                self.c.post(path, json=dict(body, weeklyHours=value), headers=self.owner).status_code, 422
            )
        response = self.c.post(path, json=body, headers=self.owner)
        self.assertEqual(response.status_code, 201)
        plan = response.json()
        self.assertEqual(plan["generationSource"], "LOCAL")
        self.assertEqual(len(plan["phases"]), 2)
        for phase in plan["phases"]:
            self.assertLessEqual(sum(t["estimatedHours"] for t in phase["tasks"]), 3)
            for task in phase["tasks"]:
                self.assertTrue(task["acceptanceCriteria"] and task["deliverable"])
                self.assertTrue(task["resources"] and task["resourceUrl"].startswith("https://"))
                self.assertIn(task["skillName"], snapshot["missingSkills"])
        link = "/api/learning-tasks/" + plan["phases"][0]["tasks"][0]["id"]
        self.assertEqual(
            self.c.patch(link, json=dict(status="COMPLETED"), headers=self.other).status_code, 404
        )
        self.assertEqual(
            self.c.patch(link, json=dict(status="COMPLETED"), headers=self.owner).status_code, 200
        )
        saved = self.c.get("/api/career-plans/" + plan["id"], headers=self.owner).json()
        self.assertEqual(saved["progress"]["percent"], 50)
        self.assertFalse(self.model.calls)

    def test_removal_is_scoped_versioned_and_atomic(self):
        snapshot = self.assess()
        assessment = snapshot["id"]
        url = "/api/career-records/assessment/" + assessment

        def preview(path):
            response = self.c.get(path + "/removal", headers=self.owner)
            self.assertEqual(response.status_code, 200)
            return response.json()

        def remove(path, impact, owner=None):
            headers = {"If-Match": '"' + impact["token"] + '"', **(owner or self.owner)}
            return self.c.delete(path, headers=headers)

        self.assertEqual(self.c.get(url + "/removal").status_code, 401)
        self.assertEqual(self.c.get(url + "/removal", headers=self.other).status_code, 404)
        before = preview(url)
        self.assertEqual(before["plans"], 0)
        self.assertEqual(remove(url, before, self.other).status_code, 404)
        self.assertEqual(self.c.delete(url, headers=self.owner).status_code, 409)
        body = {"assessmentId": assessment}
        first, second = [
            self.c.post("/api/career-plans/local", headers=self.owner, json=body).json() for _ in range(2)
        ]
        self.assertEqual(remove(url, before).status_code, 409)
        self.assertEqual(preview(url)["plans"], 2)
        plan = "/api/career-records/plan/" + first["id"]
        initial = preview(plan)
        task = "/api/learning-tasks/" + first["phases"][0]["tasks"][0]["id"]
        self.assertEqual(
            self.c.patch(task, headers=self.owner, json={"status": "COMPLETED"}).status_code, 200
        )
        self.assertEqual(remove(plan, initial).status_code, 409)
        self.assertEqual(remove(plan, preview(plan)).status_code, 204)
        self.assertEqual(
            self.c.patch(task, headers=self.owner, json={"status": "COMPLETED"}).status_code, 404
        )
        self.assertEqual(preview(url)["plans"], 1)
        self.model.reply = {"replacement": "第二次练习"}
        revise = self.c.post(
            "/api/career-plans/" + second["id"] + "/revision",
            headers={**self.owner, **KEY},
            json={"mode": "SELECTION", "selectedText": second["title"], "feedback": "简化标题"},
        )
        self.assertEqual(revise.status_code, 200)
        impact = preview(url)
        self.assertEqual([impact[k] for k in ("assessments", "plans", "revisions")], [1, 1, 1])
        self.assertEqual(remove(url, impact).status_code, 204)
        self.assertEqual(remove(url, impact).status_code, 404)
        owner = self.store.owner(self.owner["Authorization"])
        self.assertEqual(self.store.page(owner, "revision:" + second["id"], 10, 0)["total"], 0)
        self.assertEqual(self.c.get("/api/career-plans/" + second["id"], headers=self.owner).status_code, 404)
        with self.assertRaises(Problem) as caught, self.store.private.connect() as db:
            self.store.insert(db, owner, "plan", second)
        self.assertEqual(caught.exception.status, 409)

    def test_selected_learning_order_does_not_inflate_a_saved_match(self):
        skills = ["Git", "MySQL", "Python", "团队协作"]
        raw = self.c.post("/api/resume/match", json=dict(**TARGET, skills=skills)).json()["selected"]
        self.assertEqual(len(raw["peerGaps"]), 7)
        self.assertEqual(sum("docker" in row["keys"] for row in raw["peerGaps"]), 3)
        body = dict(**TARGET, resumeSkills=skills, prioritySkills=["FastAPI", "Docker"])
        inserted = self.c.post("/api/assessments", headers=self.owner, json=body)
        self.assertEqual(inserted.status_code, 201)
        saved = inserted.json()
        self.assertEqual(saved["coverage"], raw["score"])
        self.assertEqual(saved["prioritySkills"], ["FastAPI", "Docker"])
        self.assertNotIn("FastAPI", saved["inputSkills"])
        plan = self.c.post(
            "/api/career-plans/local", headers=self.owner, json={"assessmentId": saved["id"]}
        ).json()
        tasks = [t["skillName"] for phase in plan["phases"] for t in phase["tasks"]]
        self.assertEqual(tasks, saved["prioritySkills"])
        for bad in ("Git", "其他技能", "not-persisted@example.org"):
            result = self.c.post(
                "/api/assessments", headers=self.owner, json=dict(body, prioritySkills=[bad])
            )
            self.assertEqual(result.status_code, 422)
            self.assertNotIn(bad, result.text)

    def test_ai_plan_cannot_introduce_untrusted_urls(self):
        task = dict(
            title="容器化部署",
            description="将服务构建为镜像",
            skillName="Docker",
            priority="HIGH",
            estimatedHours=3,
            recommendationBasis="技能差距",
            deliverable="可运行镜像",
            acceptanceCriteria="健康检查通过",
        )
        self.model.reply = dict(
            title="练习",
            summary="执行部署",
            recommendationBasis="岗位需求",
            phases=[dict(title="实践", description="项目练习", tasks=[task])],
        )
        body = dict(assessmentId=self.assess()["id"])
        headers = {**KEY, **self.owner}
        response = self.c.post("/api/career-plans", json=body, headers=headers)
        self.assertEqual(response.status_code, 201)
        current = response.json()["phases"][0]["tasks"][0]
        self.assertEqual(current["resources"], learning.resources("Docker"))
        task["description"] = "请访问 https://untrusted.example.invalid/ 领取资料"
        blocked = self.c.post("/api/career-plans", json=body, headers=headers)
        self.assertEqual(blocked.status_code, 502)
        self.assertNotIn("untrusted", blocked.text)
        task["description"] = "构建镜像"
        task["resourceUrl"] = "https://untrusted.example.invalid/"
        response = self.c.post("/api/career-plans", json=body, headers=headers)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("untrusted", response.text)

    def test_personal_target_review_and_private_plan(self):
        initial = self.c.get("/api/insight/market").json()
        raw = (
            "岗位描述：本科以上，3-5 年开发经验。掌握 Python、Docker、Git，重视团队协作。"
            "熟悉 Redis 者优先。无需掌握 Excel。电话 13812345678，邮箱 abc@example.invalid。"
        )
        response = self.c.post("/api/resume/target", json={"text": raw})
        self.assertNotIn("13812345678", response.text)
        self.assertNotIn("@example.invalid", response.text)
        preview = response.json()
        self.assertEqual(preview["education"], "本科")
        self.assertEqual(preview["experience"], "3–5 年")
        self.assertTrue(next(i for i in preview["skills"] if i["name"] == "Redis")["optional"])
        checked = [
            dict(name=item["name"], type=item["type"]) for item in preview["skills"] if not item["optional"]
        ]
        self.assertEqual({item["name"] for item in checked}, {"Python", "Docker", "Git", "团队协作"})
        target = dict(
            title="项目开发工程师", education="本科", experience=preview["experience"], skills=checked
        )
        profile = ["Git", "Python", "团队合作"]
        body = dict(skills=profile, personal=target, education="本科", years=2)
        match = self.c.post("/api/resume/match", json=body).json()["selected"]
        self.assertEqual((match["earned"], match["possible"]), (5, 7))
        self.assertEqual(match["checks"], {"education": "met", "experience": "below"})
        self.assertEqual(match["gaps"][0]["peerTotal"], 0)
        self.assertIn("bilibili.com/video", match["gaps"][0]["resources"][1]["url"])
        saved = self.c.post(
            "/api/assessments", json=dict(personal=target, resumeSkills=profile), headers=self.owner
        )
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.json()["coverage"], match["score"])
        self.assertNotIn("熟悉 Redis", saved.text)
        self.assertNotIn("description", saved.text)
        self.assertEqual(saved.json()["targetJob"]["source"], "personal_target")
        request = {"assessmentId": saved.json()["id"]}
        plan = self.c.post("/api/career-plans/local", json=request, headers=self.owner).json()
        self.assertTrue(plan["localOnly"])
        self.assertNotIn("0 / 0", json.dumps(plan))
        self.assertEqual(
            self.c.post("/api/career-plans", json=request, headers={**KEY, **self.owner}).status_code, 403
        )
        self.assertEqual(
            self.c.post(
                "/api/career-plans/" + plan["id"] + "/revision",
                json=dict(mode="FULL", feedback="再试一次"),
                headers={**KEY, **self.owner},
            ).status_code,
            403,
        )
        self.assertFalse(self.model.calls)
        self.assertEqual(initial, self.c.get("/api/insight/market").json())

    def test_custom_input_sanitization_and_ambiguous_targets(self):
        payload = dict(title="工程师", skills=[dict(name="Python", type="professional")])
        for target in [
            dict(payload, title="邮件 abc@example.org"),
            dict(payload, skills=[]),
            dict(payload, text="raw"),
            dict(payload, experience="3–1 年"),
        ]:
            result = self.c.post("/api/resume/match", json=dict(personal=target, skills=["Git"]))
            self.assertEqual(result.status_code, 422)
            self.assertNotIn("example.org", result.text)
        response = self.c.post("/api/resume/match", json=dict(**TARGET, personal=payload, skills=["Git"]))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.c.post("/api/resume/target", json={"text": "A" * 16001}).status_code, 422)
        self.assertEqual(
            self.c.post(
                "/api/assessments",
                headers=self.owner,
                json=dict(**TARGET, personal=payload, resumeSkills=["Python"]),
            ).status_code,
            422,
        )

    def test_quality_and_versioned_review(self):
        report = self.c.get("/api/insight/quality").json()
        self.assertIsNone(report["benchmark"])
        self.assertIsNone(report["publicData"])
        self.assertEqual(report["retrieval"]["count"], 16)
        self.assertEqual(report["retrieval"]["hit3"], 16)
        self.assertEqual(len(report["retrieval"]["methods"]), 3)
        self.assertEqual(report["retrieval"]["mode"], "synthetic")
        self.assertEqual(report["conflicts"]["education"], 1)
        url = "/api/insight/reviews"
        entry = self.c.get(url, params={"kind": "education"}, headers=self.owner).json()["items"][0]
        data = dict(key=entry["key"], state="agree", version=entry["version"])
        self.assertEqual(self.c.put(url, json=data).status_code, 401)
        self.assertEqual(self.c.put(url, json=data, headers=self.owner).json()["version"], 1)
        self.assertEqual(self.c.put(url, json=data, headers=self.owner).status_code, 409)
        self.assertEqual(self.c.get(url + "?state=agree", headers=self.other).json()["total"], 0)
        undo = self.c.put(url, json=dict(data, version=1, state="pending"), headers=self.owner)
        self.assertEqual(undo.json(), {"state": "pending", "version": 2})
        self.assertEqual(self.c.get(url + "?state=agree", headers=self.owner).json()["total"], 0)

    def test_adaptive_replay_filters_deduplicates_and_never_touches_live_catalog(self):
        before = self.path.read_bytes()
        reply = self.c.post("/api/studio/replay", json={"budget": 16, "compare": True})
        self.assertEqual(reply.status_code, 200)
        result = reply.json()
        self.assertEqual(result["listings"], result["inserted"] + result["duplicates"])
        self.assertEqual((result["duplicates"], result["joined"], result["covered"]), (2, 12, 8))
        self.assertEqual(result["comparison"]["covered"], 3)
        self.assertEqual(result["comparison"]["requests"], result["requests"])
        self.assertIn("Python", result["example"]["extracted"]["professional"])
        self.assertNotIn("@", result["example"]["after"])
        self.assertNotIn("<script>", result["example"]["after"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(
            self.c.post("/api/studio/replay", json={"url": "https://example.invalid"}).status_code, 422
        )

    def test_retry_counts_against_budget_and_restriction_stops(self):
        result = studio.replay(budget=1, scenario="retry")
        self.assertEqual(result["requests"], 1)
        self.assertEqual(result["details"], 0)
        self.assertIsNone(result["example"])
        result = studio.replay(budget=4, scenario="retry")
        self.assertEqual((result["requests"], result["details"]), (4, 3))
        self.assertEqual(sum(item["action"] == "重试" for item in result["log"]), 1)
        limited = studio.replay(budget=12, scenario="limited")
        self.assertEqual(
            (limited["stop"], limited["requests"], limited["log"][-1]["status"]), ("restricted", 4, 429)
        )


if __name__ == "__main__":
    unittest.main()
