"""Enrich an existing BOSS queue with the bundled collector's logged-in detail parser."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict, deque
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "collectors/boss-zhipin-scraper/scripts"))
import boss_cdp_raw as boss
import requests
from jobinsight.collectors.boss_automation import BossExecutionSettings
from jobinsight.quality.jd_cleaning import clean_jd_text

BASE = "https://www.zhipin.com"


def rules():
    response = requests.get(BASE + "/robots.txt", allow_redirects=False, timeout=12)
    if response.status_code != 200 or "User-agent: *" not in response.text:
        raise RuntimeError("robots unavailable")
    policy = RobotFileParser()
    policy.parse(response.text.splitlines())
    active = False
    blocks = []
    for line in response.text.splitlines():
        key, _, v = line.split("#")[0].partition(":")
        v = v.strip()
        if key.strip().lower() == "user-agent":
            active = v == "*"
        elif active and key.strip().lower() == "disallow" and v:
            blocks.append(
                re.escape(v.removesuffix("$")).replace(r"\*", ".*") + ("$" if v.endswith("$") else "")
            )
    return policy, blocks


def permitted(url, policy, blocks):
    return (
        bool(re.fullmatch(r"https://www\.zhipin\.com/job_detail/[A-Za-z0-9_-]{14,64}\.html", url))
        and policy.can_fetch("*", url)
        and not any(re.match(p, urlsplit(url).path) for p in blocks)
    )


def read(cdp, sid, job):
    url = job["job_link"]
    cdp.events.clear()
    res = cdp.send("Page.navigate", {"url": url}, sid)
    if res.get("error") or res.get("result", {}).get("errorText"):
        return "navigation_error", None
    for delay in (6, 4):
        time.sleep(delay)
        value = cdp.eval_js(boss.EXTRACT_DETAIL_JS, sid)
        result = json.loads(value or "{}")
        text = result.get("page_text", "")
        actual = urlsplit(result.get("url", ""))
        if (
            actual.hostname != "www.zhipin.com"
            or re.search(r"security_check|/user/|/login|captcha|verify", actual.path, re.I)
            or re.search(
                r"访问过于频繁|安全验证|请完成验证|请先登录|访问受限|请拖动滑块|账号异常|验证后继续|操作频繁",
                text,
            )
        ):
            return "restricted", None
        for event in cdp.events:
            if event.get("method") == "Network.responseReceived":
                params = event.get("params", {})
                if params.get("type") == "Document" and params.get("response", {}).get("status") in (
                    401,
                    403,
                    429,
                ):
                    return "restricted", None
        if actual.path != urlsplit(url).path:
            return "different_page", None
        if re.search(r"该职位已关闭|职位已关闭|职位已下线|该职位不存在|职位已停止招聘|页面不存在", text):
            return "expired", None
        try:
            result.update(boss.extract_detail_fields(result))
        except boss.DetailLoginRequiredError:
            return "login_required", None
        except boss.DetailExtractionError:
            continue
        detail = boss.build_detail_record(job, result)
        clean = clean_jd_text(detail["jd"])
        if clean.cleaning_status != "clean":
            return "needs_review", None
        salary = cdp.eval_js(
            "document.querySelector('.job-banner .salary,.job-primary .salary')?.innerText || ''", sid
        )
        if salary and re.fullmatch(r"\d+(?:\.\d+)?[-~]\d+(?:\.\d+)?[Kk](?:·\d{1,2}薪)?", salary.strip()):
            detail["salary"] = salary.strip()
        detail["jd"] = clean.cleaned_jd
        detail.pop("boss_active_status", None)
        return "clean", detail
    return "unavailable", None


def prepare_queue(directory, database):
    """Round-robin occupations, newest first. Never include login/session parameters."""
    grouped = defaultdict(deque)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for row in db.execute("""SELECT job_id,source_url,job_title,company_name,salary_raw,city,
             occupation_category,experience,education FROM jobs
             WHERE source='boss_zhipin' AND detail_status='list_only' ORDER BY collected_at DESC,id DESC"""):
            if not re.fullmatch(
                r"https://www\.zhipin\.com/job_detail/[A-Za-z0-9_-]{14,64}\.html", row["source_url"]
            ):
                continue
            grouped[row["occupation_category"]].append(
                dict(
                    job_id=row["job_id"],
                    job_link=row["source_url"],
                    title=row["job_title"],
                    boss_name=row["company_name"],
                    salary=row["salary_raw"] or "",
                    location=row["city"],
                    tags=[row["experience"], row["education"]],
                    occupation_category=row["occupation_category"],
                )
            )
    jobs = []
    while any(grouped.values()):
        for items in grouped.values():
            if items:
                jobs.append(items.popleft())
    directory.mkdir(exist_ok=True, parents=True)
    with (directory / "queue.json").open("x", encoding="utf8") as handle:
        json.dump({"jobs": jobs}, handle, ensure_ascii=False)
    return len(jobs)


def collect(directory, database, limit, since=date.min):
    BossExecutionSettings.load().require_live_execution()
    policy, blocks = rules()
    delay = max(15, policy.crawl_delay("*") or 0)
    jobs = json.loads((directory / "queue.json").read_text(encoding="utf8"))["jobs"]
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        pending = set(
            db.execute(
                "SELECT job_id,source_url FROM jobs WHERE source='boss_zhipin' AND detail_status='list_only' AND substr(collected_at,1,10)>=?",
                (since.isoformat(),),
            )
        )
    out = directory / "checked"
    out.mkdir(exist_ok=True)
    done = {f.stem for f in out.glob("*.json")}
    for f in directory.glob("probe-output.json"):
        done.update(r["job_id"] for r in json.loads(f.read_text(encoding="utf8")))
    journal = directory / "attempts.jsonl"
    if journal.exists():
        for line in journal.read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            if row["status"] in ("expired", "unavailable", "needs_review"):
                done.add(row["job_id"])
    queue = [
        j
        for j in jobs
        if re.fullmatch("[0-9a-f]{16}", j["job_id"])
        and j["job_id"] not in done
        and (j["job_id"], j["job_link"]) in pending
        and permitted(j["job_link"], policy, blocks)
    ][:limit]
    if not queue:
        print("Queue empty")
        return
    cdp = boss.CDPSession(9222)
    tid = None
    failures = total = 0
    seen = set()
    try:
        tid, sid = boss.create_page_session(cdp, background=False)
        cdp.send("Network.enable", {}, sid)
        for n, j in enumerate(queue, 1):
            started = time.monotonic()
            status, item = read(cdp, sid, j)
            if item and item["jd"] in seen:
                status, item = "repeated_page", None
            if item:
                seen.add(item["jd"])
                boss._atomic_write_json(str(out / (j["job_id"] + ".json")), item)
                total += 1
                failures = 0
            else:
                failures += 1
            with journal.open("a", encoding="utf8") as stream:
                stream.write(json.dumps({"job_id": j["job_id"], "status": status}) + "\n")
            print(n, len(queue), status, len(item["jd"]) if item else 0, "saved", total, flush=True)
            if status not in ("clean", "needs_review", "unavailable", "expired") or failures >= 3:
                break
            if n < len(queue):
                time.sleep(max(0, delay - (time.monotonic() - started)))
    finally:
        if tid:
            cdp.send("Target.closeTarget", {"targetId": tid})
        cdp.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--database", required=True, type=Path)
    p.add_argument("--limit", type=int, default=12, choices=range(1, 61))
    p.add_argument(
        "--prepare-only",
        action="store_true",
        help="Create a new local queue without browser or network access",
    )
    p.add_argument("--since", type=date.fromisoformat, default=date.min)
    a = p.parse_args()
    if a.prepare_only:
        print("queued", prepare_queue(a.folder, a.database))
    else:
        collect(a.folder, a.database, a.limit, a.since)
