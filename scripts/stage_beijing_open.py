"""Local-only staging of a dated public recruitment snapshot; no live-site or LLM access."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import replace
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from jobinsight.collectors.importer import AuthorizedFileCollector
from jobinsight.config import get_source_policy
from jobinsight.database_safety import prepare_database_for_import
from jobinsight.db import Database
from jobinsight.insight.evidence import redact
from jobinsight.quality.jd_cleaning import clean_jd_text

from scripts.collect_boss_fresh import group, norm, signature
from scripts.import_boss_fresh import insert

NAME = "beijing_open_20251201"
NOTICE = "北京市公共数据开放平台 · 单位招聘岗位信息 · 2025-12-01 历史样本"
FILE = ROOT / "data/raw/beijing_jobs_2025-12-01.csv"


def category(title):
    for pattern, label in [
        (
            "Java|Python|大模型|云计算|数据|软件|编程|网络工程|系统工程|算法|运维|后端|前端|程序员|测试开发|人工智能|信息化|嵌入式|全栈|计算机|信息安全|机器学习",
            "软件开发",
        ),
        ("产品经理|产品运营", "产品运营"),
        (
            "工程|机械|机电|技工|维修|加工|设备|检验|工艺|制造|质检|检测|数控|车工|仪器|装配|生产|研发|技术员|电气|自动化|硬件|质量|焊接",
            "制造工程",
        ),
        ("医疗|药|医师|护士|康复|护理|健康|医学|生物", "医疗健康"),
        ("教育|老师|教师|助教|教研|讲师|辅导|培训|幼师", "教育"),
        ("餐|厨师|面点|保安|保洁|物业|酒店|养老|服务员|店长|家政|美容|安保", "生活服务"),
        ("实习生HR|招聘|薪酬|社保|人事|人才|人力资源", "人力资源"),
        ("行政|档案|秘书|助理|办公室|综合管理|内勤|文员|文秘|后勤", "行政办公"),
        ("财务|会计|审计|金融|基金|出纳|税务|融资|理财|银行|证券|保险|投资", "金融财会"),
        ("广告|文案|视频|运营媒体|美术|摄影|新媒体|设计|编辑|美工|编导", "设计新媒体"),
        ("物流|采购|仓|配送|司机|驾驶|运输|快递|供应链", "物流供应链"),
        ("销售|渠道|推广|业务|商务|外贸|市场|营销|店员|招商|运营|客户经理|营业|电商", "市场营销"),
        ("咨询|客服|售后|客户服务|前台|接待", "客户服务"),
    ]:
        if re.search(pattern, title, re.I):
            return label
    return group(title)


def prepare(database, source_file=FILE):
    origin = get_source_policy("beijing_open_recruitment_jobs")
    if origin.license_status != "confirmed" or not origin.license_url:
        raise ValueError("Missing public data attribution")
    adapter = AuthorizedFileCollector(
        source_file,
        source_name=NAME,
        source_url=origin.base_url,
        license_name=origin.license_name,
        license_url=origin.license_url,
        license_status=origin.license_status,
    )
    adapter.policy = replace(
        adapter.policy,
        display_allowed=True,
        llm_processing_allowed=False,
        dataset_type="historical_open_data",
        notes=NOTICE,
    )
    adapter.check_license()
    with database.connect() as db:
        old = db.execute("SELECT job_id,company_name,job_title,city,job_description FROM jobs").fetchall()
    ids = {r[0] for r in old}
    names = {signature(r[1], r[2], r[3]) for r in old}
    bodies = {norm(r[4]) for r in old if r[4]}
    with source_file.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    retained = []
    for n, r in enumerate(rows, 2):
        employer = unicodedata.normalize("NFKC", r["企业名称"]).strip()
        role = unicodedata.normalize("NFKC", r["岗位名称"]).strip()
        if not employer or not role or not r["工作地点"].strip().startswith("北京"):
            continue
        if len(r["岗位要求"]) < 120:
            continue
        cleaned = clean_jd_text(r["岗位要求"])
        body = redact(cleaned.cleaned_jd)
        if (
            cleaned.cleaning_status != "clean"
            or len(norm(body)) < 100
            or re.search(
                r"省略|另见|详见附件|招聘简章|[.…]{2,}$|未完|详见网站|点击查看|https?://|@|\d{10,}|[，,、：:]$",
                body,
            )
        ):
            continue
        # Some published fields stop mid-sentence. Require a sentence boundary or a clear closing phrase.
        if not re.search(
            r"[。.;!?)]$|(?:经验|能力|精神|优先|要求|录用|优先考虑|意识|责任感|工作|毕业生|加分项|合作|"
            r"一金|五险|出差|熟练|记录|学历|职称|软件|福利|问题|专业|建议|更佳|力强|任务|管理|以上|加班|保险|思维|服务|流程|保养|意识强|执行|沟通|提成|正直|嗜好|犯罪史|人员|洞察力|不坐班|努力|部署|机制|用品|岗位|语言|居住证|架构|客户|拓展|规范|特点|市场|等)$",
            body,
        ):
            continue
        if norm(body) != norm(r["岗位要求"]) or re.search(
            r"\d{7,}|联系电话|联系人|邮箱|微信号|\bQQ\b", body, re.I
        ):
            continue
        if not re.search("负责|要求|能力|经验|学历|岗位|职责|熟悉|具备|掌握|专业|工作内容|资格|任职", body):
            continue
        if any(redact(v) != v for v in (role, employer)):
            continue
        try:
            start, end = [
                datetime.strptime(r[k].strip(), "%d/%m/%Y").date() for k in ("登记开始时间", "登记结束时间")
            ]
        except ValueError:
            continue
        if end < start:
            continue
        name = signature(employer, role, "北京")
        key = "bj-" + hashlib.sha256("\n".join(name).encode()).hexdigest()[:20]
        if not all(name) or name in names or norm(body) in bodies or key in ids:
            continue
        edu = re.search(r"学历不限|本科|硕士|博士|大专|高中|中专", body)
        experience = re.search(
            r"经验不限|无需经验|应届毕业生|\d{1,2}(?:[-~至]\d{1,2})?年以上(?=.{0,10}经验)", body
        )
        raw = dict(
            job_id=key,
            job_title=role,
            company_name=employer,
            city="北京",
            province="北京",
            occupation_category=category(role),
            job_description=body,
            employment_type=r["用工形式"],
            salary_raw=r["薪资范围"],
            education=edu[0] if edu else None,
            experience=experience[0] if experience else None,
            published_at=start.isoformat(),
            collected_at="2025-12-01",
            registration_end=end.isoformat(),
            dataset=NOTICE,
            csv_line=n,
        )
        job = adapter.normalize(raw)
        if (
            job.detail_status != "full_jd"
            or job.salary_period != "month"
            or job.salary_min is None
            or not (1000 <= job.salary_min <= job.salary_max <= 200000)
        ):
            continue
        job.job_description = body
        retained.append((raw, job, cleaned))
        names.add(name)
        bodies.add(norm(body))
        ids.add(key)
    return adapter.policy, retained


def stage(path, apply=False):
    if not path.is_file():
        raise ValueError("Missing database")
    catalog = Database(path)
    policy, items = prepare(catalog)
    result = dict(eligible=len(items), companies=len({j.company_name for _, j, _ in items}), inserted=0)
    if not items or not apply:
        return result
    with catalog.connect() as db:
        if db.execute("SELECT 1 FROM data_sources WHERE dataset_type='synthetic_demo'").fetchone():
            raise ValueError("Select a real catalog")
    result["backup"] = prepare_database_for_import(path)["backup_path"]
    if not result["backup"]:
        raise ValueError("Missing backup")
    source_id = catalog.register_source(policy)
    with catalog.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if [j.job_id for _, j, _ in prepare(catalog)[1]] != [j.job_id for _, j, _ in items]:
            raise ValueError("Catalog changed during staging")
        insert(db, items, source_id, source=NAME, origin=policy.base_url)
        result["inserted"] = len(items)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    opts = parser.parse_args()
    if not opts.database.is_file():
        parser.error("Supply existing catalog")
    print(json.dumps(stage(opts.database, opts.apply), ensure_ascii=False))
