"""Collect only new BOSS listings with a verified JD. Never insert partial listings."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from jobinsight.collectors import boss_public
from jobinsight.insight.evidence import redact
from jobinsight.quality.jd_cleaning import clean_jd_text

from scripts import collect_boss_details as browser

CARDS = r"""JSON.stringify(Array.from(document.querySelectorAll('.sub-li a.job-info,.company-job-item a.job-info'),a=>{
 const box=a.closest('.sub-li'), company=a.closest('.company-job-item')?.parentElement?.parentElement?.querySelector('.company-info');
 const field=(e,s)=>e?.querySelector(s)?.textContent?.trim()||'';
 const names=box?[...box.querySelectorAll('.sub-li-bottom .name')].map(x=>x.textContent.trim()):[];
 const tags=Array.from(a.querySelectorAll('.job-text span'),x=>x.textContent.trim()).filter(Boolean);
 let city=names[1]||tags.shift()||'';
 return {url:a.href,title:field(a,'.name'),salary:field(a,'.salary'),tags,
   company:names[0]||company?.innerText?.trim().split('\n')[0]||'',
   location:city.split(/[·\s]/)[0],industry:field(box,'.sub-li-bottom .type')}
}))"""


def norm(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())


def signature(company, title, city):
    return (norm(company), norm(title), norm(city))


def catalog(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT job_id,source_url,company_name,job_title,city,job_description FROM jobs"
        ).fetchall()
    return (
        {r[0] for r in rows},
        {r[1] for r in rows},
        {signature(*r[2:5]) for r in rows},
        {norm(r[5]) for r in rows if r[5]},
    )


def group(title):
    title = unicodedata.normalize("NFKC", title).replace(" ", "")
    if re.search("营销老师|软件销售|产品销售|电话销售|店员|营业员|收银", title):
        return "市场营销"
    if re.search("导师|教学|班主任|单词速记|家教", title):
        return "教育"
    if re.search("顺丰|搬运工|跑外卖|送文件", title):
        return "物流供应链"
    if re.search("逻辑设计与验证|机械设计|电气设计", title):
        return "制造工程"
    if re.search("客服|售后专员", title):
        return "客户服务"
    if re.search(
        "开发工程师|软件|算法|数据分析|数据工程|测试工程师|功能测试|车载测试|大数据|前端|后端|嵌入式|程序员|运维",
        title,
    ):
        return "软件开发"
    if re.search("产品经理|产品运营|产品实习", title):
        return "产品运营"
    return boss_public.category(title)


def new_cards(cards, existing, policy, blocks):
    ids, links, sigs, _ = existing
    groups = defaultdict(deque)
    seen = set()
    for card in cards:
        link = card["url"]
        if not browser.permitted(link, policy, blocks):
            continue
        identifier = hashlib.md5(link.encode(), usedforsecurity=False).hexdigest()[:16]
        city, company, title = card["location"], card["company"], card["title"]
        identity = signature(company, title, city)
        if (
            identifier in ids
            or link in links
            or identity in sigs
            or link in seen
            or identity in seen
            or not all(identity)
            or not re.fullmatch(r"[\u4e00-\u9fff]{2,9}", city)
            or re.search("学历|经验|不限|本科|博士|硕士|大专", city)
        ):
            continue
        seen.update([link, identity])
        label = group(title)
        groups[label].append(
            dict(
                job_id=identifier,
                job_link=link,
                title=title,
                boss_name=company,
                company=company,
                location=city,
                occupation_category=label,
                tags=card["tags"],
                salary=card["salary"],
                company_industry=card["industry"],
            )
        )
    rows = []
    for priority in ("软件开发", "产品运营"):
        rows.extend(groups.pop(priority, []))
    while any(groups.values()):
        for tasks in groups.values():
            if tasks:
                rows.append(tasks.popleft())
    return rows


def discover(cdp, existing, policy, blocks):
    tabs = cdp.send("Target.getTargets")["result"]["targetInfos"]
    tab = next((t for t in tabs if t["type"] == "page" and t["url"].startswith(browser.BASE + "/")), None)
    if not tab:
        raise RuntimeError("Open the public homepage in the dedicated browser")
    sid = cdp.send("Target.attachToTarget", {"targetId": tab["targetId"], "flatten": True})["result"][
        "sessionId"
    ]
    try:
        cards = json.loads(cdp.eval_js(CARDS, sid))
        return new_cards(cards, existing, policy, blocks)
    finally:
        cdp.send("Target.detachFromTarget", {"sessionId": sid})


def collect(folder, path, limit):
    browser.BossExecutionSettings.load().require_live_execution()
    policy, blocks = browser.rules()
    db = catalog(path)
    out = folder / "checked"
    out.mkdir(parents=True, exist_ok=True)
    cdp = browser.boss.CDPSession(9222)
    tid = None
    try:
        queue = folder / "queue.json"
        if not queue.exists():
            jobs = discover(cdp, db, policy, blocks)
            if not jobs:
                raise RuntimeError("No new listings on the current page")
            with queue.open("x", encoding="utf8") as handle:
                json.dump({"jobs": jobs}, handle, ensure_ascii=False)
        jobs = json.loads(queue.read_text(encoding="utf8"))["jobs"]
        log = folder / "attempts.jsonl"
        tried = (
            {json.loads(line)["job_id"] for line in log.read_text(encoding="utf8").splitlines()}
            if log.exists()
            else set()
        )
        done = list(out.glob("*.json"))
        bodies = db[3] | {norm(json.loads(f.read_text(encoding="utf8"))["jd"]) for f in done}
        count = len(done)
        print("candidates", len(jobs), "saved", count, flush=True)
        tid, sid = browser.boss.create_page_session(cdp, background=False)
        cdp.send("Network.enable", {}, sid)
        failures = attempts = 0
        last = 0
        for j in jobs:
            if count >= limit or attempts >= limit + 15:
                break
            key = j["job_id"]
            if (
                key in tried
                or key in db[0]
                or not re.fullmatch("[0-9a-f]{16}", key)
                or (out / (key + ".json")).exists()
                or not browser.permitted(j["job_link"], policy, blocks)
            ):
                continue
            time.sleep(max(0, last + max(15, policy.crawl_delay("*") or 0) - time.monotonic()))
            attempts += 1
            last = time.monotonic()
            status, item = browser.read(cdp, sid, j)
            if item:
                body = redact(item["jd"])
                if norm(body) in bodies:
                    status, item = "duplicate", None
                elif (
                    len(norm(body)) < 95
                    or re.search(
                        "登录后查看|展开全部职位描述|点击展开完整|扫码查看|登录查看完整|登录后可见", body
                    )
                    or clean_jd_text(body).cleaning_status != "clean"
                ):
                    status, item = "incomplete", None
            if item:
                item["jd"] = body
                bodies.add(norm(body))
                browser.boss._atomic_write_json(str(out / (key + ".json")), item)
                count += 1
                failures = 0
            else:
                failures += 1
            with log.open("a", encoding="utf8") as f:
                f.write(json.dumps(dict(job_id=key, status=status)) + "\n")
            print(
                attempts,
                status,
                j["occupation_category"],
                len(item["jd"]) if item else 0,
                "saved",
                count,
                flush=True,
            )
            if (
                status not in ("clean", "needs_review", "unavailable", "expired", "duplicate", "incomplete")
                or failures >= 3
            ):
                break
    finally:
        if tid:
            cdp.send("Target.closeTarget", {"targetId": tid})
        cdp.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--database", type=Path, required=True)
    p.add_argument("--limit", type=int, default=20, choices=range(1, 51))
    a = p.parse_args()
    collect(a.folder, a.database, a.limit)
