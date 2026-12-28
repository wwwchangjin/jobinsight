"""No network or model calls: add new jobs to a temporary BOSS catalog only."""

import json
import tempfile
import unittest
from pathlib import Path
from urllib.robotparser import RobotFileParser

from jobinsight.collectors import boss_public
from jobinsight.db import Database
from jobinsight.pipeline import run_collection

from scripts import collect_boss_fresh as fresh
from scripts import import_boss_fresh as importer
from scripts.extract_boss_details import selection


class NewJobsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "jobs.db"
        self.db = Database(self.file)
        self.folder = self.root / "incoming"
        self.checked = self.folder / "checked"
        self.checked.mkdir(parents=True)
        self.rules = RobotFileParser()
        self.rules.parse(["User-agent: *", "Disallow: /job_detail/l"])
        original = self.card(1)
        run_collection(boss_public.stage(self.root / "seed", self.prepare([original]), []), self.db)
        self.body = "负责新系统的需求分析、详细设计和测试验收，并与产品团队协作解决技术问题。熟悉 Java 和 MySQL 的基本用法，能够设计关系数据库并完成查询优化。具有良好的团队合作精神和沟通能力，熟练掌握接口开发流程，能够独立设计测试用例，维护应用运行日志和技术文档。"

        self.body = fresh.clean_jd_text(self.body).cleaned_jd

    def card(self, i):
        return dict(
            url="https://www.zhipin.com/job_detail/" + str(i) * 16 + ".html",
            location="上海",
            title=f"嵌入式开发工程师{i}",
            company="测试公司",
            tags=["经验不限", "本科"],
            industry="制造业",
            salary="12-18K",
        )

    def prepare(self, cards):
        return fresh.new_cards(cards, (set(), set(), set(), set()), self.rules, [])

    def save(self, jobs):
        (self.folder / "queue.json").write_text(json.dumps(dict(jobs=jobs)), encoding="utf8")

    def add(self, j, body, **kwargs):
        data = dict(
            job_id=j["job_id"],
            job_link=j["job_link"],
            title=j["title"],
            company=j["company"],
            location=j["location"],
            jd=body,
        )
        data.update(kwargs)
        (self.checked / (j["job_id"] + ".json")).write_text(json.dumps(data), encoding="utf8")

    def test_candidates_exclude_existing_reposts_and_disallowed_urls(self):
        known = self.card(1)
        repost = {**self.card(2), "title": known["title"]}
        param = {**self.card(3), "url": self.card(3)["url"] + "?key=x"}
        new = self.card(4)
        rows = fresh.new_cards([known, repost, param, new, new], fresh.catalog(self.file), self.rules, [])
        self.assertEqual([r["job_link"] for r in rows], [new["url"]])
        self.assertEqual(fresh.group("软件销售经理"), "市场营销")
        self.assertEqual(fresh.group("前端开发工程师"), "软件开发")

    def test_only_verified_unique_bodies_enter_db_no_updates(self):
        jobs = self.prepare([self.card(n) for n in (1, 2, 3, 4)])
        self.save(jobs)
        self.add(jobs[0], self.body + "已存在")
        self.add(jobs[1], self.body)
        self.add(jobs[2], self.body)
        self.assertEqual(importer.review(self.folder, self.file)["eligible"], 1)
        report = importer.review(self.folder, self.file, True)
        self.assertTrue(Path(report["backup"]).is_file())
        self.assertEqual(report["inserted"], 1)
        self.assertEqual(importer.review(self.folder, self.file, True)["eligible"], 0)
        with self.db.connect() as db:
            rows = db.execute("SELECT detail_status,job_description FROM jobs ORDER BY id").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(tuple(rows[0]), ("list_only", None))
            self.assertEqual(tuple(rows[1]), ("full_jd", self.body))
            self.assertEqual(db.execute("SELECT count(*) FROM cleaned_job_descriptions").fetchone()[0], 1)
        self.assertEqual(len(selection(self.folder, self.file)[0]), 1)

    def test_invalid_or_wrong_job_text_rejects_the_whole_batch(self):
        jobs = self.prepare([self.card(2), self.card(3)])
        self.save(jobs)
        self.add(jobs[0], self.body)
        for bad in [
            dict(jd="职位描述"),
            dict(job_link=jobs[0]["job_link"]),
            dict(jd=self.body + "电话 13812345678"),
        ]:
            d = bad.pop("jd", self.body + "安全校验")
            self.add(jobs[1], d, **bad)
            with self.assertRaises(ValueError):
                importer.review(self.folder, self.file, True)
            with self.db.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
