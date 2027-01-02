"""A bounded collector over a real loopback API with an independent CSV feed.

The feed is synthetic. No user-controlled URL, browser session or production write
is involved. Demo construction and the interactive replay use the same pipeline.
"""

import csv
import json
import re
import sys
import threading
from time import perf_counter
from collections import Counter
from contextlib import contextmanager
from datetime import date
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from jobinsight.collectors.base import CollectionPage, Collector
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector
from jobinsight.config import PROJECT_ROOT
from jobinsight.db import Database
from jobinsight.education import normalize_education, EDUCATION_NORMALIZATION_VERSION
from jobinsight.models import SourcePolicy, utc_now
from jobinsight.pipeline import run_collection
from jobinsight.policy import assert_collectable
from jobinsight.quality.jd_cleaning import CLEANING_VERSION, clean_jd_text
from jobinsight.skills import SkillNormalizer

FILES = PROJECT_ROOT / "data" / "synthetic" / "studio"
VERSION = "studio_rules_v1"
SOURCE = "studio_synthetic"
POLICY = SourcePolicy(
    name=SOURCE,
    kind="synthetic_loopback_api",
    base_url="https://example.invalid/studio",
    license_status="confirmed",
    license_name="JobInsight 自制合成岗位",
    collection_allowed=True,
    display_allowed=True,
    llm_processing_allowed=True,
    dataset_type="synthetic_demo",
)
PAGE_SIZE = 16
CITIES = ("上海", "杭州", "北京", "深圳", "成都")
COMPANIES = ("星屿", "橙川", "新桥", "青瓷", "闻溪", "若木", "岸线", "浅山")
LEVELS = ("本科", "本科", "本科", "大专", "硕士", "本科", "大专", "学历不限")
EXPERIENCE = ("1-3年", "3-5年", "在校/应届", "经验不限", "5-10年", "1-3年", "1年以内", "经验不限")


def fixtures():
    payload = json.loads((FILES / "positions.json").read_text(encoding="utf-8"))
    if payload.get("kind") != "synthetic_catalog" or payload.get("schema") != "studio-2":
        raise ValueError("unexpected fixture")
    listings, details = [], {}
    for i, group in enumerate(payload["sectors"]):
        for j, role in enumerate(group["roles"]):
            name, salary = role["title"], role["salary"]
            code = f"S{i + 1:02}-{j + 1:02}"
            city = CITIES[(i + j) % len(CITIES)]
            company = COMPANIES[(i * 3 + j) % len(COMPANIES)] + group["industry"] + "（合成）"
            listings.append(
                dict(
                    job_id=code,
                    title=name,
                    company=company,
                    salary=salary,
                    location=city,
                    company_industry=group["industry"],
                    tags=f"{EXPERIENCE[j]} | {LEVELS[j]}",
                    occupation_category=group["occupation"],
                    detailAvailable=j != 7,
                    job_link="https://example.invalid/studio/" + code,
                )
            )
            if j == 7:
                continue
            skills, soft = role["skills"], role["soft"]
            years = (
                "1年以上相关经验",
                "3至5年相关经验",
                "面向在校生或应届毕业生",
                "经验不限",
                "5年以上相关经验",
                "1至3年相关经验",
                "1年以内相关经验",
            )[j]
            level = "本科" if code == "S04-04" else LEVELS[j]
            extra = "另需了解 AI 的使用边界。" if j == 0 else ""
            sentence = f"在{city}的{group['industry']}团队，{name}将{role['project']}。"
            jd = (
                f"<p>{sentence}</p>\n<p>任职条件：{level}，{years}。"
                f"专业要求：{skills}。协作要求：{soft}。{extra}</p>\n"
                f"<p>阶段交付：{role['delivery']}。每一项结果都要说明输入来源、关键步骤和验收条件，"
                "记录异常的定位过程，并在同伴复查后完成修改。</p>"
            )
            if j == 0:
                jd += "\n立即登录\n联系邮箱 demo@example.invalid\n<script>example()</script>"
            if code == "S07-07":
                jd = "信息不完整，详见后续公告。"
            details[code] = {"job_id": code, "jd": jd}
    # Deliberately repeat two boundary rows to exercise overlap handling.
    listings.insert(PAGE_SIZE, listings[PAGE_SIZE - 1])
    listings.insert(PAGE_SIZE * 2, listings[PAGE_SIZE * 2 - 1])
    return listings, details


@contextmanager
def local_feed(scenario):
    listings, details = fixtures()
    attempts = Counter()

    def respond(path):
        attempts[path] += 1
        if match := re.fullmatch(r"/jobs/([1-9]\d?)", path):
            start = (int(match[1]) - 1) * PAGE_SIZE
            return (
                200,
                {"items": listings[start : start + PAGE_SIZE], "more": start + PAGE_SIZE < len(listings)},
            )
        elif match := re.fullmatch(r"/detail/(S\d{2}-\d{2})", path):
            code = match[1]
            if (
                scenario == "limited"
                and sum(v for k, v in attempts.items() if k.startswith("/detail")) >= 4
            ):
                return (429, {})
            elif scenario == "retry" and code == "S01-01" and attempts[path] == 1:
                return (503, {})
            elif code in details:
                return (200, details[code])
            else:
                return (404, {})
        else:
            return (404, {})

    # A browser worker has no loopback sockets. Use the same fixture responses.
    if sys.platform == "emscripten":
        yield respond
        return

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_payload(*respond(self.path))

        def send_payload(self, status, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=2)


def fetch(port, path):
    if callable(port):
        return port(path)
    client = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        client.request("GET", path)
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()


def join_csv(rows):
    issues = []
    with (FILES / "enrichment.csv").open(encoding="utf-8-sig", newline="") as source:
        for item in csv.DictReader(source):
            key = item["岗位编号"]
            target = rows.get(key)
            if not target:
                issues.append(dict(id=key, reason="找不到对应岗位"))
            elif item["岗位名称"] != target["list"]["title"] or "supplement" in target:
                issues.append(dict(id=key, reason="编号冲突，保留列表记录"))
            else:
                date.fromisoformat(item["发布时间"])
                target["supplement"] = item
    return issues


def collect(budget=56, strategy="adaptive", scenario="normal"):
    if (
        not 1 <= budget <= 64
        or strategy not in ("adaptive", "sequential")
        or scenario not in ("normal", "retry", "limited")
    ):
        raise ValueError("invalid replay controls")
    assert_collectable(POLICY)
    rows, log = {}, []
    stops, requested, received, duplicate = "complete", 0, 0, 0
    coverage = Counter()
    with local_feed(scenario) as port:
        for page in range(1, 11):
            status, payload = fetch(port, f"/jobs/{page}")
            if status != 200:
                raise ValueError("feed unavailable")
            for listed in payload["items"]:
                key = listed["job_id"]
                if key in rows:
                    duplicate += 1
                    continue
                rows[key] = {"job_id": key, "list": listed, "metadata": {"page": page}}
            log.append(
                dict(
                    action="列表",
                    target=f"第 {page} 页",
                    status=status,
                    reason=f"返回 {len(payload['items'])} 条，累计 {len(rows)} 个唯一岗位",
                )
            )
            if not payload["more"]:
                break
        issues = join_csv(rows)
        queue = [r for r in rows.values() if r["list"]["detailAvailable"]]
        while queue and requested < budget:
            # Minimize the largest gap in usable detail coverage. Results of
            # previous reads affect the next selection, including short JDs.
            next_row = (
                min(queue, key=lambda r: coverage[r["list"]["occupation_category"]])
                if strategy == "adaptive"
                else queue[0]
            )
            queue.remove(next_row)
            occupation = next_row["list"]["occupation_category"]
            reason = (
                f"{occupation}已有 {coverage[occupation]} 条合格详情，优先补足"
                if strategy == "adaptive"
                else "按列表顺序读取"
            )
            for attempt in range(2):
                requested += 1
                status, data = fetch(port, "/detail/" + next_row["job_id"])
                log.append(
                    dict(
                        action="详情" if not attempt else "重试",
                        target=next_row["job_id"],
                        status=status,
                        reason=reason if not attempt else "上一次返回 503，仅重试一次",
                    )
                )
                if status in (401, 403, 429):
                    stops = "restricted"
                    log[-1]["reason"] = "访问受限，立即停止后续请求"
                    break
                if status == 200 and data.get("job_id") == next_row["job_id"]:
                    next_row["detail"] = data
                    received += 1
                    if clean_jd_text(data.get("jd")).cleaning_status == "clean":
                        coverage[occupation] += 1
                    else:
                        log[-1]["reason"] += "；文本过短，隔离复核"
                    break
                if status != 503 or requested >= budget:
                    break
            if stops == "restricted":
                break
        if queue and requested >= budget and stops != "restricted":
            stops = "budget"
    return list(rows.values()), dict(
        strategy=strategy,
        scenario=scenario,
        budget=budget,
        requests=requested,
        stop=stops,
        listings=len(rows) + duplicate,
        duplicates=duplicate,
        jobs=len(rows),
        details=received,
        clean=sum(coverage.values()),
        covered=len(coverage),
        pages=page,
        log=log,
        issues=issues,
        joined=sum("supplement" in r for r in rows.values()),
        coverage=[
            dict(label=label, count=coverage[label])
            for label in sorted({r["list"]["occupation_category"] for r in rows.values()})
        ],
    )


class StudioCollector(Collector):
    policy = POLICY

    def __init__(self, rows):
        self.rows = rows
        self.adapter = BossZhipinJSONCollector(FILES / "positions.json", policy=POLICY)

    def request_page(self, page_number):
        return CollectionPage(page_number, "local://studio/joined", 200, {}, self.rows, False)

    def source_record_id(self, raw_record):
        return raw_record["job_id"]

    def normalize(self, raw_record):
        job = self.adapter.normalize(raw_record)
        if extra := raw_record.get("supplement"):
            job.employment_type, job.published_at = extra["用工形式"], extra["发布时间"]
        return job


def fields(text):
    """Extract only marked clauses, without consulting the generator's labels."""

    def clause(name):
        match = re.search(name + r"[:：]([^。；;]+)", text)
        return match[1].strip() if match else ""

    condition = clause("任职条件")
    years = re.search(r"(\d+)(?:至\d+)?年(?:以上)?相关经验", condition)
    return dict(
        education=re.split("[,，]", condition)[0] or None,
        years=int(years[1]) if years and "以内" not in condition else None,
        professional=[x.strip() for x in clause("专业要求").split("、") if x.strip()]
        + (["AI"] if " AI " in text else []),
        soft=[x for x in [clause("协作要求")] if x],
    )


def derive(database, rows):
    rules, stamp = SkillNormalizer(), utc_now()
    stats = Counter()
    with database.connect() as db:
        for item in rows:
            if not item.get("detail"):
                continue
            code = item["job_id"]
            job = db.execute("SELECT id FROM jobs WHERE source=? AND job_id=?", (SOURCE, code)).fetchone()
            result = clean_jd_text(item["detail"]["jd"])
            db.execute(
                """INSERT INTO cleaned_job_descriptions
                (source, job_id, cleaning_version, cleaning_status, cleaned_jd, quality_flags_json, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    SOURCE,
                    code,
                    CLEANING_VERSION,
                    result.cleaning_status,
                    result.cleaned_jd,
                    json.dumps(result.quality_flags),
                    stamp,
                    stamp,
                ),
            )
            if result.cleaning_status != "clean":
                stats["quarantined"] += 1
                continue
            data = fields(result.cleaned_jd)
            cursor = db.execute(
                """INSERT INTO job_extractions
                (job_db_id,source,job_id,model_requested,model_response,prompt_version,status,input_quality,
                education,experience_years_min,professional_skills_json,soft_skills_json,
                started_at,finished_at,created_at,updated_at)
                VALUES (?,?,?,'local-rules','local-rules',?,'success','clean',?,?,?,?,?,?,?,?)""",
                (
                    job[0],
                    SOURCE,
                    code,
                    VERSION,
                    data["education"],
                    data["years"],
                    json.dumps(data["professional"]),
                    json.dumps(data["soft"]),
                    stamp,
                    stamp,
                    stamp,
                    stamp,
                ),
            )
            education = normalize_education(data["education"])
            db.execute(
                """INSERT INTO normalized_education
                (source,job_id,normalization_version,education_raw,education_normalized,education_source,
                 normalization_reason,created_at,updated_at) VALUES (?,?,?,?,?,'f2_extraction',?,?,?)""",
                (
                    SOURCE,
                    code,
                    EDUCATION_NORMALIZATION_VERSION,
                    data["education"],
                    education.education_normalized,
                    education.normalization_reason,
                    stamp,
                    stamp,
                ),
            )
            for kind in ("professional", "soft"):
                for value in data[kind]:
                    normalized = rules.normalize(value, kind)
                    if value not in result.cleaned_jd:
                        raise ValueError("ungrounded synthetic skill")
                    db.execute(
                        """INSERT INTO normalized_skills
                        (job_db_id,extraction_id,source,job_id,model_requested,prompt_version,
                        normalization_version,original_skill,normalized_skill,original_skill_type,skill_type,
                        skill_category,quality_status,normalization_reason,created_at,updated_at)
                        VALUES (?,?,?,?,'local-rules',?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            job[0],
                            cursor.lastrowid,
                            SOURCE,
                            code,
                            VERSION,
                            rules.version,
                            value,
                            normalized.normalized_skill,
                            kind,
                            normalized.skill_type,
                            normalized.skill_category,
                            normalized.quality_status,
                            normalized.normalization_reason,
                            stamp,
                            stamp,
                        ),
                    )
                    stats[normalized.quality_status] += 1
    return dict(stats)


def execute(database, **options):
    started = perf_counter()
    rows, run = collect(**options)
    summary = run_collection(StudioCollector(rows), database)
    run["inserted"] = summary.jobs_inserted
    run["skills"] = derive(database, rows)
    first = next((row for row in rows if row.get("detail")), None)
    run["example"] = None
    if first:
        raw = first["detail"]["jd"]
        clean = clean_jd_text(raw)
        run["example"] = dict(
            id=first["job_id"],
            title=first["list"]["title"],
            before=raw,
            after=clean.cleaned_jd,
            flags=clean.quality_flags,
            extracted=fields(clean.cleaned_jd),
            supplement=first.get("supplement"),
        )
    with database.connect() as db:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("SQLite integrity check failed")
    run["elapsed"] = round((perf_counter() - started) * 1000)
    return run


def replay(**options):
    with TemporaryDirectory(prefix="ji-studio-") as folder:
        return execute(Database(Path(folder) / "replay.db"), **options)


def build(destination):
    """Build once in a sibling temporary directory. Never replace an existing DB."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError("请选择一个新文件，现有数据库将保留。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as folder:
        path = Path(folder) / "studio.db"
        run = execute(Database(path))
        with destination.open("xb") as output:
            output.write(path.read_bytes())
        return run
