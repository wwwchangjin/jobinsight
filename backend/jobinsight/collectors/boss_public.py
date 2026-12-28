"""One public BOSS homepage, optional linked details. No search, login, cookies or redirects."""

import hashlib
import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import requests

from jobinsight.collectors.boss_automation import BossExecutionSettings
from jobinsight.collectors.boss_validation import (
    require_valid_preflight,
    validate_boss_json,
)
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector
from jobinsight.config import PROJECT_ROOT, get_source_policy

BASE = "https://www.zhipin.com/"
PUBLIC_ROOT = PROJECT_ROOT / "data" / "raw" / "boss_public"
DETAIL = re.compile(r"/job_detail/[a-zA-Z0-9_-]{14,64}\.html")


def text(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def field(fragment, name):
    found = re.search(r'<(?:p|span|div)\s+class="' + name + r'"[^>]*>(.*?)</(?:p|span|div)>', fragment, re.S)
    return text(found[1]) if found else ""


def category(title):
    for pattern, group in [
        ("会计|财务|出纳|审计|理财|信贷|证券|银行|保险|金融|车险|保单|理赔|催收", "金融财会"),
        ("人事|招聘|人力资源|猎头|HR", "人力资源"),
        (
            "物流|仓库|仓管|分拣|采购|供应链|快递|仓储|配送|送货|送餐员|骑手|外卖员|顺丰站点|顺丰同城",
            "物流供应链",
        ),
        ("教师|老师|家教|助教|课程顾问|讲师|培训师|教练", "教育"),
        ("软件|程序员|前端|后端|算法|Java|Python|数据开发|运维", "软件开发"),
        ("设计|剪辑|主播|新媒体|短视频|摄影|直播|美工|团播|信息流优化", "设计新媒体"),
        ("市场|推广|销售|营销|电商|业务员|业务助理|商务|运营|客户经理|营业员|店员", "市场营销"),
        ("机械|制造|普工|焊工|质检|工艺|生产|装配|电工|技工|操作工|车间|cnc|iso审核|粉料", "制造工程"),
        ("客服|售后|服务员|服务经理|前台|接待|社区服务", "客户服务"),
        ("后勤|文员|资料整理|登记员", "行政办公"),
        ("保洁|安检|家政|保安|护理师|化妆师|清洗师傅|打扫", "生活服务"),
    ]:
        if re.search(pattern, title, re.I):
            return group
    return "其他岗位"


def parse_home(page):
    jobs = {}
    for block in re.findall(r'<div class="sub-li">(.*?)</li>', page, re.S):
        link = re.search(r'href="(/job_detail/[^"]+)"', block)
        if not link or not DETAIL.fullmatch(link[1]):
            continue
        top, _, bottom = block.partition('class="sub-li-bottom"')
        title, company = field(top, "name"), field(bottom, "name")
        tags = re.search(r'<p class="job-text">(.*?)</p>', top, re.S)
        parts = [text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", tags[1], re.S)] if tags else []
        if not title or not company or len(parts) < 3:
            continue
        url = BASE.rstrip("/") + link[1]
        # Same identifier convention as the existing boss_cdp_raw collector.
        key = hashlib.md5(url.encode(), usedforsecurity=False).hexdigest()[:16]
        jobs[key] = dict(
            job_id=key,
            job_link=url,
            title=title,
            location=parts[0],
            tags=parts[1:3],
            job_labels=parts[3:],
            company=company,
            company_industry=field(bottom, "type"),
            salary=field(top, "salary"),
            occupation_category=category(title),
        )
    if not jobs:
        raise ValueError("No matching public cards")
    return list(jobs.values())


class PublicFeed:
    def __init__(self):
        BossExecutionSettings.load().require_live_execution()
        self.rules = RobotFileParser()
        self.checked = False
        self.last = 0
        self.wait = 5
        self.calls = 0

    def get(self, path):
        if not self.checked:
            rules = requests.get(BASE + "robots.txt", timeout=10, allow_redirects=False)
            body = rules.content.decode("utf-8-sig")
            if rules.status_code != 200 or "User-agent: *" not in body:
                return 403, ""
            # urllib is prefix-only. Additionally enforce * and $ for the site's wildcard group.
            active = False
            self.blocks = []
            for line in body.splitlines():
                k, _, v = line.split("#")[0].partition(":")
                v = v.strip()
                if k.strip().lower() == "user-agent":
                    active = v == "*"
                elif active and k.strip().lower() == "disallow" and v:
                    self.blocks.append(
                        re.escape(v.removesuffix("$")).replace(r"\*", ".*") + ("$" if v.endswith("$") else "")
                    )
            self.rules.parse(body.splitlines())
            self.wait = max(self.wait, self.rules.crawl_delay("*") or 0)
            self.checked = True
        url = BASE.rstrip("/") + path
        if (
            self.calls >= 4
            or (path != "/" and not DETAIL.fullmatch(path))
            or not self.rules.can_fetch("*", url)
            or any(re.match(p, path) for p in self.blocks)
        ):
            return 403, ""
        if self.calls:
            time.sleep(max(0, self.wait - (time.monotonic() - self.last)))
        self.calls += 1
        result = requests.get(url, timeout=12, allow_redirects=False)
        self.last = time.monotonic()
        body = result.content.decode("utf-8", "replace")
        if result.status_code != 200:
            return result.status_code, ""
        if re.search(r"<title>[^<]*(安全验证|验证码|登录|访问受限|访问异常|直聘验证)", body):
            return 403, ""
        return 200, body


def parse_detail(page):
    block = re.search(r'<div[^>]*class="[^"]*\bjob-sec-text\b[^"]*"[^>]*>(.*?)</div>', page, re.S)
    if not block:
        return ""
    return text(block[1])


def stage(folder, jobs, details, *, captured=None):
    folder.mkdir(parents=True, exist_ok=False)
    listing, full = folder / "jobs.json", folder / "details.json"
    listing.write_text(
        json.dumps(
            dict(
                origin=BASE,
                scraped_at=captured or datetime.now(timezone.utc).isoformat(),
                total=len(jobs),
                jobs=jobs,
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    full.write_text(json.dumps(dict(details=details), ensure_ascii=False), encoding="utf-8")
    return adapter(folder)


class PublicAdapter(BossZhipinJSONCollector):
    def request_page(self, page_number):
        page = super().request_page(page_number)
        page.request_url = BASE
        for row in page.records:
            row["metadata"]["acquisition"] = "public_home"
            row["list"]["occupation_category"] = category(row["list"].get("title") or "")
        return page

    def normalize(self, raw_record):
        job = super().normalize(raw_record)
        job.occupation_category = category(job.job_title or "")
        return job


def adapter(folder: Path):
    listing, details = folder / "jobs.json", folder / "details.json"
    BossExecutionSettings.load().require_existing_json_processing()
    require_valid_preflight(validate_boss_json(listing, details, require_occupation=False))
    return PublicAdapter(listing, details, policy=get_source_policy("boss_zhipin"))
