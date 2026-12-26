"""Resume checks with generated documents only. No personal files or remote models."""

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image

from jobinsight.api.app import create_app
from jobinsight.insight import resume, resume_reader, studio
from jobinsight.insight.evidence import redact

EXAMPLE = """姓名：虚构的候选人
电话：13812345678
邮箱：java@example.invalid
工作经验：2 年
学历：本科
技能：Git、MySQL、Python、团队合作
示例项目：使用 Python 整理记录。
暂未接触 Docker，正在学习 FastAPI 和 Redis。
"""
SOURCE = "studio_synthetic"
TARGET = {"jobId": "S01-01", "source": SOURCE}


def word_document(xml_header="", macro=False):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "word/document.xml",
            xml_header
            + """
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:body><w:tbl><w:tr><w:tc>
            <w:p><w:r><w:t>专业技能：Py</w:t></w:r><w:r><w:t>thon、MySQL</w:t></w:r></w:p>
            <w:p><w:r><w:t>学历：硕士</w:t></w:r></w:p>
            </w:tc></w:tr></w:tbl></w:body></w:document>""",
        )
        if macro:
            archive.writestr("word/vbaProject.bin", b"fixture")
    return data.getvalue()


def pdf_document(pages=1, text="Python MySQL Git"):
    """Generate a simple, valid PDF with a positioned text layer and an xref table."""
    stream = f"BT /F1 12 Tf 30 130 Td ({text}) Tj ET\n"
    ids = " ".join(f"{n + 5} 0 R" for n in range(pages))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {pages} /Kids [{ids}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}endstream",
    ] + [
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 300] "
        "/Resources << /Font << /F1 3 0 R >> >> /Contents 4 0 R >>"
    ] * pages
    output = "%PDF-1.5\n"
    offsets = "0000000000 65535 f \n"
    for index, item in enumerate(objects, 1):
        offsets += f"{len(output):010} 00000 n \n"
        output += f"{index} 0 obj\n{item}\nendobj\n"
    start = len(output)
    size = len(objects) + 1
    output += f"xref\n0 {size}\n{offsets}trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    return output.encode("ascii")


def facts(text):
    return resume.extract(resume_reader.decode(text.encode(), "txt"), [])


class DocumentTests(unittest.TestCase):
    def test_unicode_aliases_and_boundaries(self):
        result = facts("熟练使用Ｃ＋＋、C#、C 语言、JS、JavaScript、MySQL、Vue3、K8s、Postgres、PPT")
        skills = {s["key"]: s["mentions"] for s in result["skills"]}
        self.assertEqual(skills["javascript"], 2)
        self.assertEqual(
            set(skills),
            {"c++", "c#", "c", "javascript", "mysql", "vuejs", "kubernetes", "postgresql", "powerpoint"},
        )
        self.assertEqual(
            [s["name"] for s in facts("C++、C#、JavaScript、MySQL")["skills"]],
            ["C++", "C#", "JavaScript", "MySQL"],
        )

    def test_exclude_learning_and_copied_requirements(self):
        result = facts(
            "求职意向：Java 工程师\n学习计划\nDocker、Excel\n任职要求\n"
            "本科，5年工作经验，需要 MySQL\n项目经历\n暂未掌握 Redis，熟练使用 Git。"
            "正在自学 Java，Python\n个人技能：Git、Go"
        )
        self.assertEqual({s["key"] for s in result["skills"]}, {"git", "go"})
        self.assertTrue({"Docker", "Excel", "MySQL", "Redis", "Java", "Python"} <= set(result["excluded"]))
        self.assertIsNone(result["education"])
        self.assertIsNone(result["years"])

    def test_resume_evidence_prefers_actions_with_metrics_without_returning_text(self):
        sample = (
            "技能：Python、Git、MySQL、K8s\n"
            "项目经历：用 Python 清洗订单。\n"
            "用 Python 整理商品清单，处理 1200 条数据。使用 Git 维护版本。\n"
            "2025 年熟悉 MySQL 8.0。但不会 PHP。\n"
            "暂未接触 Docker 但熟悉 Kafka。任职要求：熟悉 Go，3年经验。\n"
            "岗位要求：\nElasticsearch、Rust。"
        )
        result = facts(sample)
        skills = {skill["key"]: skill for skill in result["skills"]}
        self.assertEqual(set(skills), {"python", "git", "mysql", "kubernetes", "kafka"})
        self.assertEqual(skills["python"]["evidence"], "quantified")
        self.assertEqual(skills["python"]["line"], 1)
        self.assertEqual(skills["python"]["evidenceLine"], 3)
        self.assertEqual(skills["git"]["evidence"], "action")
        self.assertEqual(skills["mysql"]["evidence"], "listed")
        self.assertEqual(skills["kafka"]["evidence"], "listed")
        self.assertNotIn("1200", str(result))
        self.assertNotIn("商品清单", str(result))
        self.assertIsNone(result["years"])

    def test_explicit_degree_and_total_only(self):
        self.assertIsNone(facts("2023年毕业，2024年参与1年项目")["years"])
        self.assertEqual(facts("两年开发经验，学士")["years"], 2)
        self.assertEqual(facts("两年开发经验，学士")["education"], "本科")
        self.assertEqual(facts("工作年限 1.5 年")["years"], 1.5)
        self.assertTrue(facts("在校生，暂无工作经历")["graduate"])
        english = facts(
            "Bachelor of Science\n3 years of work experience\nCurrently learning Java\nSkills: Git"
        )
        self.assertEqual((english["education"], english["years"]), ("本科", 3))
        self.assertEqual(english["excluded"], ["Java"])

    def test_contact_details_do_not_become_skills(self):
        result = facts("姓名：Java\nGit@example.org\nhttps://example.invalid/SQL\n熟悉 Python")
        self.assertEqual([s["name"] for s in result["skills"]], ["Python"])
        for value in ("13812345678", "abc@example.invalid", "https://example.invalid", "sk-123456789"):
            self.assertNotIn(value, redact("示例" + value + "。"))
        self.assertEqual(facts("x" * 79000)["skills"], [])
        sales = facts("主要负责电话销售、微信营销。微信号：demo_user123")
        self.assertEqual([s["name"] for s in sales["skills"]], ["电话销售", "微信营销"])
        self.assertNotIn("demo_user123", redact("微信号：demo_user123"))
        self.assertNotIn("13012345678", redact("手机号码：13012345678"))

    def test_plain_text_encodings(self):
        for encoding in ("utf-8-sig", "gb18030", "utf-16"):
            with self.subTest(encoding=encoding):
                result = resume_reader.decode("项目：Python".encode(encoding), "md")
                self.assertEqual(result["text"], "项目：Python")

    def test_ocr_scans_and_page_limit(self):
        file = BytesIO()
        Image.new("RGB", (80, 80), "white").save(file, "PNG")
        with patch.object(resume_reader, "recognize", return_value="学 历 本 科 Python") as ocr:
            for data, fmt in ((file.getvalue(), "png"), (pdf_document(text="1"), "pdf")):
                result = resume_reader.decode(data, fmt)
                self.assertEqual(result["text"], "学历本科 Python")
                self.assertEqual(result["ocrPages"], 1)
            self.assertEqual(ocr.call_count, 2)
            with self.assertRaisesRegex(resume_reader.InvalidResume, "scan_limit"):
                resume_reader.decode(pdf_document(5, "1"), "pdf")
            with self.assertRaisesRegex(resume_reader.InvalidResume, "page_limit"):
                resume_reader.decode(pdf_document(9), "pdf")


class ResumeApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name) / "fixture.db"
        studio.build(cls.path)
        cls.client = TestClient(create_app(cls.path))
        cls.addClassCleanup(cls.client.close)

    def parse(self, data, kind="txt", content_type="application/octet-stream"):
        return self.client.post(
            "/api/resume/parse/" + kind, content=data, headers={"Content-Type": content_type}
        )

    def postings(self, data, kind="csv", content_type="application/octet-stream"):
        return self.client.post(
            "/api/resume/postings/" + kind, content=data, headers={"Content-Type": content_type}
        )

    def test_csv_deduplicates_and_keeps_optional_requirements_separate(self):
        header = "岗位名称,公司,城市,职业方向,岗位要求,联系邮箱\n"
        record = '工程师,测试公司,北京,软件开发,"<p>本科，3年工作经验。\n熟悉 Python 和 Git。Redis 优先。电话 13812345678</p>",private@example.org\n'
        other = "技术岗,测试公司,上海,软件开发,熟悉 Docker 和 Git,\n"
        raw = header + record + record + other + "无要求,,,,,\n"
        before = self.client.get("/api/insight/market").json()
        for encoding in ("utf-8-sig", "gb18030"):
            resp = self.postings(raw.encode(encoding))
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["total"], 4)
            self.assertEqual(len(data["items"]), 2)
            self.assertEqual(data["skipped"][0]["duplicate"], 1)
            self.assertEqual(data["skipped"][1]["reason"], "missing")
            self.assertEqual(data["redacted"], 2)
            self.assertNotIn("private@example.org", resp.text)
            self.assertNotIn("13812345678", resp.text)
            self.assertNotIn("熟悉 Python", resp.text)
            first = data["items"][0]
            self.assertEqual(first["target"]["experience"], "3 年以上")
            self.assertEqual(first["target"]["category"], "软件开发")
            self.assertEqual([h["name"] for h in first["hints"] if h["optional"]], ["Redis"])
            self.assertEqual(len(first["target"]["skills"]), 2)
            self.assertTrue(all(not h["quote"] for h in first["hints"]))
            self.assertEqual(resp.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/api/insight/market").json(), before)

    def test_json_and_disjoint_issues(self):
        good = {
            "job_title": "测试岗位",
            "skills": ["SQL", "Python"],
            "requirements": "Docker 为加分项",
            "education": "不限",
            "experience": "1-3年",
            "contact": "not-for-display",
        }
        raw = json.dumps(
            {
                "items": [
                    good,
                    {**good, "city": "深圳"},
                    {"title": "x", "jd": "Redis 优先"},
                    {"title": "y", "jd": "测试资料"},
                    "bad row",
                    {**good, "title": "user@example.invalid"},
                    {**good, "title": "=1+1"},
                    {"title": "过长", "jd": "abcdefghi" * 900},
                ]
            }
        ).encode()
        response = self.postings(raw, "json")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("not-for-display", response.text)
        self.assertNotIn("user@example.invalid", response.text)
        batch = response.json()
        self.assertEqual(batch["total"], 8)
        self.assertEqual(len(batch["items"]), 2)
        self.assertEqual(
            [r["reason"] for r in batch["skipped"]],
            ["optional", "unknown", "fields", "fields", "fields", "long"],
        )
        self.assertEqual(batch["items"][0]["target"]["education"], "学历不限")
        self.assertEqual(batch["items"][0]["target"]["experience"], "1–3 年")

    def test_batch_matches_individual_coverage_and_does_not_use_other_fields(self):
        sample = [
            {"title": "服务端", "jd": "本科，1–3年开发经验。掌握 Python、SQL 和 Docker，重视团队协作。"},
            {"title": "平台", "jd": "掌握 Docker、Kubernetes、Git。"},
            {"title": "分析师", "jd": "掌握 SQL、Python，Redis 优先。"},
        ]
        before = {p.name: p.read_bytes() for p in self.path.parent.glob("*.db")}
        rows = self.postings(json.dumps(sample).encode(), "json").json()["items"]
        targets = [r["target"] for r in rows]
        req = {"skills": ["Python", "SQL", "团队合作"], "education": "大专", "years": 2}
        result = self.client.post("/api/resume/compare-list", json=dict(**req, targets=targets))
        self.assertEqual(result.status_code, 200)
        data = result.json()
        self.assertEqual([r["index"] for r in data["ranking"]], [2, 0, 1])
        self.assertEqual([r["score"] for r in data["ranking"]], [100.0, 71.4, 0])
        self.assertEqual(data["ranking"][1]["checks"], {"education": "below", "experience": "met"})
        self.assertEqual((data["gaps"][0]["name"], data["gaps"][0]["count"]), ("Docker", 2))
        self.assertTrue(data["gaps"][0]["resources"])
        for item in data["ranking"]:
            selected = self.client.post(
                "/api/resume/match", json=dict(**req, personal=targets[item["index"]])
            ).json()["selected"]
            self.assertEqual(item["score"], selected["score"])
            self.assertEqual(item["checks"], selected["checks"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.path.parent.glob("*.db")})

    def test_malformed_table_and_limits(self):
        for raw, kind, code in [
            (b"", "csv", "invalid_table"),
            (b"not JSON", "json", "invalid_table"),
            (b"{}", "json", "invalid_table"),
            (b"[]", "json", "invalid_table"),
            (b"title,title,jd\nx,y,z", "csv", "table_header"),
            (b"\xff", "csv", "invalid_table"),
            (b"title,jd\n" + b"x,Python\n" * 101, "csv", "table_rows"),
            (b" " * 524289, "json", "table_too_large"),
        ]:
            resp = self.postings(raw, kind)
            self.assertEqual(resp.status_code, 413 if code in ("table_rows", "table_too_large") else 422)
            self.assertEqual(resp.json()["error"], code)
        self.assertEqual(self.postings(b"x", "csv", "text/html").status_code, 415)
        self.assertEqual(
            self.client.post("/api/resume/compare-list", json={"skills": [], "targets": []}).status_code, 422
        )

    def test_no_raw_resume_or_pii_in_results_or_databases(self):
        response = self.parse(EXAMPLE.encode())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        values = response.json()
        skills = {i["name"]: i for i in values["skills"]}
        self.assertEqual(set(skills), {"Git", "MySQL", "Python", "团队协作"})
        self.assertEqual((skills["Python"]["line"], skills["Python"]["mentions"]), (6, 2))
        self.assertEqual((values["education"], values["years"]), ("本科", 2))
        self.assertEqual(set(values["excluded"]), {"Docker", "FastAPI", "Redis"})
        for phrase in ("13812345678", "虚构的候选人", "java@example.invalid", "整理记录"):
            self.assertNotIn(phrase, response.text)
            for file in self.path.parent.glob("*.db*"):
                self.assertNotIn(phrase.encode(), file.read_bytes())

    def test_real_pdf_and_docx_workers(self):
        for payload, kind in ((pdf_document(), "pdf"), (word_document(), "docx")):
            with self.subTest(kind=kind):
                result = self.parse(payload, kind)
                self.assertEqual(result.status_code, 200, result.text)
                values = result.json()
                self.assertEqual(values["format"], kind.upper())
                self.assertEqual(values["ocrPages"], 0)
                self.assertTrue({"Python", "MySQL"} <= {s["name"] for s in values["skills"]})
                self.assertNotIn("SQL", [s["name"] for s in values["skills"]])

    def test_size_type_and_unsafe_markup(self):
        tests = [
            (b"test", "exe", 415),
            (b"", "txt", 422),
            (b"x" * (resume_reader.MAX_BYTES + 1), "txt", 413),
            (b"x" * (resume_reader.MAX_TEXT + 1), "txt", 422),
            (b"%PDF-corrupt", "pdf", 422),
            (b"PK\x03\x04", "txt", 422),
            (word_document(macro=True), "docx", 422),
            (word_document('<!DOCTYPE demo [<!ENTITY x "fixture">]>'), "docx", 422),
        ]
        for payload, kind, expected in tests:
            with self.subTest(kind=kind, length=len(payload)):
                response = self.parse(payload, kind)
                self.assertEqual(response.status_code, expected)
                self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(self.parse(b"abc", "txt", "text/plain").status_code, 415)

    def test_weighted_score_quotes_projection_and_manual_correction(self):
        payload = dict(
            **TARGET,
            skills=["Ｐｙｔｈｏｎ", "python3", "MySQL", "Git", "团队合作"],
            education="本科",
            years=2,
        )
        data = self.client.post("/api/resume/match", json=payload).json()
        selected = data["selected"]
        self.assertEqual((data["total"], data["assessable"]), (64, 55))
        self.assertEqual((selected["score"], selected["earned"], selected["possible"]), (63.6, 7, 11))
        self.assertEqual(selected["checks"], {"education": "met", "experience": "met"})
        self.assertTrue(all(s["name"] in s["quote"] for s in selected["matched"] + selected["gaps"]))
        self.assertEqual({s["name"] for s in selected["gaps"]}, {"FastAPI", "Docker"})
        self.assertTrue(all(s["projected"] == 81.8 and s["resources"] for s in selected["gaps"]))
        payload.update(education="高中", years=0)
        after = self.client.post("/api/resume/match", json=payload).json()["selected"]
        self.assertEqual(after["score"], selected["score"])
        self.assertEqual(after["checks"], {"education": "below", "experience": "below"})
        payload["skills"].append("Docker")
        after = self.client.post("/api/resume/match", json=payload).json()["selected"]
        self.assertEqual(after["score"], selected["gaps"][0]["projected"])
        self.assertEqual([i["name"] for i in after["gaps"]], ["FastAPI"])

    def test_invalid_input_and_no_unverified_matches(self):
        for body, code in (
            (dict(skills=["Java"], source="other", jobId="S01-01"), 404),
            (dict(skills=["Java"], jobId="S01-08"), 404),
            (dict(skills=["Java"], years=-2), 422),
            (dict(skills=["example@example.invalid"]), 422),
            (dict(skills=["微信号：demo_user123"]), 422),
            (dict(skills=["Java"], text="not-persisted"), 422),
        ):
            response = self.client.post("/api/resume/match", json=body)
            self.assertEqual(response.status_code, code, response.text[:80])
            self.assertNotIn("not-persisted", response.text)
        result = self.client.post("/api/resume/match", json=dict(skills=["Java"], occupation="不存在")).json()
        self.assertEqual(result["assessable"], 0)
        self.assertIsNone(result["selected"])


if __name__ == "__main__":
    unittest.main()
