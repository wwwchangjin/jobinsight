"""Offline checks for verified, incremental BOSS detail updates."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.robotparser import RobotFileParser

from jobinsight.collectors import boss_public
from jobinsight.db import Database
from jobinsight.llm.deepseek_client import TokenUsage
from jobinsight.pipeline import run_collection

from scripts import collect_boss_details as collector
from scripts import extract_boss_details as skills
from scripts import import_boss_details as importer


class TestDetailBatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "sample.db"
        self.db = Database(self.path)
        self.folder = self.root / "incoming"
        self.folder.mkdir()
        self.out = self.folder / "checked"
        self.out.mkdir()
        self.jobs = [
            dict(
                job_id=str(i) * 16,
                job_link="https://www.zhipin.com/job_detail/" + str(i) * 16 + ".html",
                title="软件开发" + str(i),
                company="测试公司",
                location="上海",
                tags=["本科", "经验不限"],
            )
            for i in (1, 2)
        ]
        run_collection(boss_public.stage(self.root / "base", self.jobs, []), self.db)

    def add(self, n=0):
        data = self.jobs[n]
        item = dict(
            job_id=data["job_id"],
            job_link=data["job_link"],
            salary="12-18K",
            jd="负责Python项目开发与维护，维护自动化测试环境并编写技术文档。要求能使用MySQL与Redis，参与技术评审和产品迭代，完成系统性能优化，排查各类数据库故障。需要团队合作经验。测试手机号 13812345678。"
            + str(n),
        )
        item["jd"] += (
            "根据项目要求设计数据同步流程，维护数据采集服务和已有的数据任务，开发和部署自动化构建方案。"
        )
        (self.out / (str(n) + ".json")).write_text(json.dumps(item), encoding="utf8")
        return item

    def test_dry_run_then_repeat_keeps_previous_data(self):
        self.add()
        self.assertEqual(importer.apply_batch(self.folder, self.path)["updated"], 0)
        result = importer.apply_batch(self.folder, self.path, True)
        self.assertEqual(result["updated"], 1)
        self.assertTrue(Path(result["backup"]).is_file())
        self.assertEqual(importer.apply_batch(self.folder, self.path, True)["updated"], 0)
        with self.db.connect() as db:
            records = db.execute(
                "SELECT job_description,salary_min,detail_status FROM jobs ORDER BY id"
            ).fetchall()
            self.assertEqual(len(records), 2)
            self.assertNotIn("13812345678", records[0][0])
            self.assertEqual(records[0][1], 12000)
            self.assertEqual(records[1][2], "list_only")
            self.assertEqual(db.execute("SELECT count(*) FROM cleaned_job_descriptions").fetchone()[0], 1)

    def test_queue_only_includes_remaining_clean_links(self):
        self.add()
        importer.apply_batch(self.folder, self.path, True)
        queue = self.root / "queue"
        self.assertEqual(collector.prepare_queue(queue, self.path), 1)
        with self.assertRaises(FileExistsError):
            collector.prepare_queue(queue, self.path)
        data = json.loads((queue / "queue.json").read_text(encoding="utf8"))
        self.assertEqual([j["job_id"] for j in data["jobs"]], [self.jobs[1]["job_id"]])
        self.assertNotIn("security_id", str(data))

    def test_source_mismatch_rejects_entire_batch(self):
        self.add()
        bad = self.add(1)
        bad["job_link"] = self.jobs[0]["job_link"]
        (self.out / "1.json").write_text(json.dumps(bad), encoding="utf8")
        with self.assertRaises(ValueError):
            importer.apply_batch(self.folder, self.path, True)
        with self.db.connect() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM jobs WHERE detail_status='list_only'").fetchone()[0], 2
            )

    def test_extraction_only_sends_clean_body_and_obeys_budget(self):
        self.add()
        self.add(1)
        importer.apply_batch(self.folder, self.path, True)
        with patch.object(skills, "DeepSeekClient") as client:
            engine = client.return_value
            engine.base_url = "https://api.deepseek.com"
            engine.model = "test"
            engine.chat_json.return_value = SimpleNamespace(
                content=json.dumps(
                    dict(
                        education=None,
                        experience_years_min=None,
                        professional_skills=["Python"],
                        soft_skills=[],
                        certificates=[],
                    )
                ),
                usage=TokenUsage(10, 2, 12),
                model="test",
            )
            skills.process(self.folder, self.path, 1)
            skills.process(self.folder, self.path, 1)
            self.assertEqual(engine.chat_json.call_count, 1)
            text = engine.chat_json.call_args.args[0][-1]["content"]
            for marker in ("13812345678", "https://", "测试公司", "job_title", "job_id"):
                self.assertNotIn(marker, text)
            with self.db.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM normalized_skills").fetchone()[0], 1)

    def test_gate_blocks_unrelated_navigation(self):
        policy = RobotFileParser()
        policy.parse(["User-agent: *", "Disallow: /bad/"])
        url = self.jobs[0]["job_link"]
        self.assertTrue(collector.permitted(url, policy, []))
        for other in ("https://other.invalid/", "https://www.zhipin.com/web/user/", url + "?q=1"):
            self.assertFalse(collector.permitted(other, policy, []))
        self.assertFalse(collector.permitted(url, policy, [r"/job_detail/1.*"]))

    def test_verification_aborts_without_persisting_page(self):
        fake = SimpleNamespace(
            events=[],
            send=lambda *a: {},
            eval_js=lambda *a: json.dumps(
                {"url": "https://www.zhipin.com/web/user/", "page_text": "请完成验证"}
            ),
        )
        with patch.object(collector.time, "sleep"):
            self.assertEqual(collector.read(fake, "test", self.jobs[0]), ("restricted", None))
