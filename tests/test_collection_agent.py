import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from jobinsight.api.app import create_app
from jobinsight.collectors import boss_public
from jobinsight.database_safety import rehearse_schema_migration
from jobinsight.db import Database
from jobinsight.insight import agent
from jobinsight.llm.deepseek_client import DeepSeekAPIError, TokenUsage
from pydantic import ValidationError

from scripts.import_boss_public import review

CARD = """<li><div class="sub-li">
<a href="/job_detail/abcdefghijklmnop.html"><p class="name">研发工程师</p><p class="salary">12-15K</p>
<p class="job-text"><span>上海</span><span>经验不限</span><span>高中</span></p></a>
<div class="sub-li-bottom"><span class="name">示例企业</span><span class="type">测试</span></div></div></li>"""


class Planner:
    def __init__(self, *moves):
        self.moves = iter(moves)
        self.history = []

    def chat_json(self, messages, **kwargs):
        self.history.append(json.loads(messages[-1]["content"]))
        tool, ids = next(self.moves)
        if tool == "error":
            raise DeepSeekAPIError("private credential")
        return SimpleNamespace(
            content=json.dumps(dict(tool=tool, ids=ids, reason="演示")),
            model="test",
            usage=TokenUsage(2, 1, 3),
        )


class CollectionAgentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Database(self.root / "test#db.db")
        self.db.initialize()
        self.enterContext(patch.object(boss_public, "PUBLIC_ROOT", self.root / "public"))
        self.enterContext(patch.dict(os.environ, JOBINSIGHT_DEMO_MODE="0"))

    def play(self, planner, **kw):
        task = agent.Task(source="studio", confirm=True, **kw)
        return agent.run(task, self.db, client=planner)

    def test_observation_changes_actions_and_limits(self):
        model = Planner(("fetch_page", [1]), ("fetch_details", [2, 3]), ("stop", []))
        result = self.play(model, budget=6)
        self.assertEqual(result["stop"], "model_stop")
        self.assertEqual(result["requests"], 3)
        self.assertEqual(result["tokens"], 9)
        self.assertGreater(model.history[1]["history"][0]["observations"][0]["records"], 0)
        self.assertEqual(len(model.history[2]["history"][1]["observations"]), 2)
        self.assertNotIn("job_id", json.dumps(model.history))
        self.assertNotIn("title", json.dumps(model.history))

    def test_limit_stops_immediately(self):
        model = Planner(("fetch_page", [1]), ("fetch_details", [2, 3, 4]), ("fetch_details", [5, 6]))
        report = self.play(model, scenario="limited", rounds=4)
        self.assertEqual(report["stop"], "restricted")
        self.assertEqual(report["requests"], 5)
        self.assertEqual(report["trace"][-1]["observations"][-1]["status"], 429)

    def test_invalid_actions_never_execute(self):
        for move in [
            ("fetch_page", [2]),
            ("fetch_page", [1, 1]),
            ("fetch_details", [1]),
            ("shell", [1]),
            ("fetch_page", ["1"]),
            ("fetch_public", [1]),
        ]:
            report = self.play(Planner(move))
            self.assertEqual(report["stop"], "invalid")
            self.assertEqual(report["requests"], 0)
        with self.assertRaises(ValidationError):
            agent.Task(source="studio", rounds=5, confirm=True)

    def test_partial_result_after_error_and_no_retry(self):
        model = Planner(("fetch_page", [1]), ("error", []))
        report = self.play(model)
        self.assertEqual(report["stop"], "model_error")
        self.assertEqual(report["calls"], 2)
        self.assertGreater(report["unique"], 0)
        self.assertNotIn("credential", str(report))

    def test_public_no_query_no_redirect_no_secrets(self):
        robots = SimpleNamespace(
            status_code=200, content=b"User-agent: *\nDisallow: /*?*\nDisallow: /job_detail/l*.html"
        )
        feed = boss_public.PublicFeed()
        with patch.object(
            boss_public.requests, "get", side_effect=[robots, SimpleNamespace(status_code=302, content=b"")]
        ) as get:
            self.assertEqual(feed.get("/?query=abc")[0], 403)
            self.assertEqual(feed.get("/job_detail/l12345678901234.html")[0], 403)
            self.assertEqual(feed.get("/")[0], 302)
            self.assertEqual(get.call_count, 2)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
        with self.assertRaises(agent.Problem):
            agent.run(agent.Task(source="public", confirm=True, budget=2), self.db, Planner())

    def test_real_adapter_against_fixture_and_reimport(self):
        two = CARD + CARD.replace("abcdefghijklmnop", "ponmlkjihgfedcba")
        model = Planner(("fetch_home", [1]), ("fetch_public", [2]))
        task = agent.Task(source="public", budget=4, confirm=True, allowPublic=True)
        with patch.object(boss_public.PublicFeed, "get", side_effect=[(200, two), (302, "")]) as get:
            result = agent.run(task, self.db, client=model)
        self.assertEqual(result["stop"], "restricted")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(result["unseen"], 2)
        self.assertNotIn("上海", json.dumps(model.history, ensure_ascii=False))
        self.assertEqual(agent.previous_public_run()["snapshot"], result["snapshot"])
        self.assertTrue(rehearse_schema_migration(self.db.path)["success"])
        self.assertEqual(review(result["snapshot"], self.db.path)["eligible"], 1)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
        first = review(result["snapshot"], self.db.path, True)
        self.assertEqual(first["inserted"], 1)
        self.assertTrue(Path(first["backup"]).exists())
        self.assertEqual(review(result["snapshot"], self.db.path, True)["inserted"], 0)
        with self.db.connect() as db:
            self.assertEqual(
                tuple(db.execute("SELECT education,detail_status FROM jobs").fetchone()),
                ("高中", "list_only"),
            )

    def test_local_api_requires_confirmation_and_origin(self):
        with (
            TestClient(create_app(self.db.path)) as client,
            patch.object(agent, "run", return_value={"calls": 1}) as runner,
        ):
            path = "/api/studio/agent"
            payload = {"source": "studio", "confirm": True}
            self.assertEqual(client.post(path, json=payload).status_code, 403)
            headers = {"X-JobInsight-Run": "agent"}
            self.assertEqual(
                client.post(
                    path, json=payload, headers={**headers, "Origin": "https://other.invalid"}
                ).status_code,
                403,
            )
            self.assertEqual(client.post(path, json={"source": "studio"}, headers=headers).status_code, 422)
            runner.assert_not_called()
            self.assertEqual(client.post(path, json=payload, headers=headers).status_code, 200)
            self.assertEqual(client.get(path).json()["latest"]["calls"], 1)
