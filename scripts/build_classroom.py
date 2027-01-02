"""Create an isolated classroom snapshot. Never copy a database, private sidecar or raw payload."""

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from jobinsight.career.market import catalog_jobs
from jobinsight.config import get_source_policy
from jobinsight.db import Database
from jobinsight.education import EDUCATION_NORMALIZATION_VERSION, normalize_education
from jobinsight.insight import target
from jobinsight.insight.evidence import redact
from jobinsight.models import utc_now
from jobinsight.services.data_service import NORMALIZATION_VERSION
from jobinsight.skills import SkillNormalizer

BOSS = "boss_zhipin"
BJ = "beijing_open_20251201"
FIELDS = (
    "job_id",
    "source",
    "company_name",
    "job_title",
    "industry",
    "occupation_category",
    "city",
    "salary_raw",
    "salary_min",
    "salary_max",
    "salary_period",
    "salary_months",
    "education",
    "experience",
    "employment_type",
    "published_at",
    "collected_at",
    "quality_status",
)


def scrub(text):
    if not isinstance(text, str):
        return text
    return re.sub(
        r"[\w.+-]+@[\w.-]+|\d{7,}|[\u4e00-\u9fff]{1,3}(?:先生|女士)(?=[,，。；:\s]|$)",
        "〔已隐藏〕",
        redact(text),
    )


def put(db, table, data):
    return db.execute(
        f"INSERT INTO {table} ({','.join(data)}) VALUES ({','.join('?' for _ in data)})", tuple(data.values())
    ).lastrowid


def local_skills(text, vocabulary, normalizer):
    names, lookup, pattern, compact, _ = vocabulary
    found = {}
    for clause, optional in target.terms(text):
        if optional:
            continue
        for match in pattern.finditer(clause):
            raw = match[0]
            key = lookup.get(raw.casefold()) or compact.get(re.sub(r"\s", "", raw.casefold()))
            if not key or key in found:
                continue
            result = normalizer.normalize(raw, "soft" if names[key] in target.SOFT else "professional")
            if result.quality_status == "accepted":
                found[key] = dict(
                    name=result.normalized_skill,
                    mention=raw,
                    type=result.skill_type,
                    group=result.skill_category,
                )
    return list(found.values())


def build(source, destination):
    if destination.exists() or destination.with_suffix(".career.db").exists():
        raise ValueError("Choose a fresh output path")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old:
        old.row_factory = sqlite3.Row

        class Catalog:
            def connect(self):
                return old

        existing = {
            j["row_id"]: j["skills"]
            for j in catalog_jobs(Catalog(), include_mentions=True)
            if j["source"] == BOSS
        }
        rows = old.execute(
            """SELECT j.*, c.cleaned_jd FROM jobs j JOIN data_sources s ON j.source=s.name
            LEFT JOIN cleaned_job_descriptions c ON c.id=(SELECT id FROM cleaned_job_descriptions
                WHERE source=j.source AND job_id=j.job_id ORDER BY updated_at DESC,id DESC LIMIT 1)
                AND c.cleaning_status='clean'
            WHERE s.display_allowed=1 AND (j.source=? OR (j.source=? AND s.license_status='confirmed'))
            ORDER BY j.id""",
            (BOSS, BJ),
        ).fetchall()
    counts = Counter(r["source"] for r in rows)
    if set(counts) != {BOSS, BJ}:
        raise ValueError("Expected both classroom sources")
    vocab = target.prepare([])
    normalizer = SkillNormalizer()
    stamp = utc_now()
    timestamps = dict(created_at=stamp, updated_at=stamp)
    catalog = Database(destination)
    catalog.initialize()
    with catalog.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        for name, policy, dataset in [
            (BOSS, "boss_zhipin", "classroom_boss"),
            (BJ, "beijing_open_recruitment_jobs", "historical_open_data"),
        ]:
            p = get_source_policy(policy)
            put(
                db,
                "data_sources",
                dict(
                    name=name,
                    kind="classroom_snapshot",
                    base_url=p.base_url,
                    license_status=p.license_status,
                    display_allowed=1,
                    dataset_type=dataset,
                    notes="课堂分析 · BOSS 直聘结构化摘要"
                    if name == BOSS
                    else "北京市公共数据开放平台 · 2025-12-01",
                    **timestamps,
                ),
            )
        for r in rows:
            boss = r["source"] == BOSS
            if not re.fullmatch(r"[a-f0-9]{16}" if boss else r"bj-[a-f0-9]{20}", r["job_id"]):
                raise ValueError("Unknown identifier")
            item = {k: scrub(r[k]) for k in FIELDS if k != "job_id"}
            item["job_id"] = r["job_id"]
            item["source"] = r["source"]
            if boss:
                if not re.fullmatch(
                    r"https://www\.zhipin\.com/job_detail/[-a-zA-Z0-9_]+\.html", r["source_url"]
                ):
                    raise ValueError("Unexpected link")
                url = r["source_url"]
                skills = [
                    s
                    for s in existing[r["id"]]
                    if all(scrub(s[k]) == s[k] for k in ("name", "mention", "group"))
                ]
                text = ""
                if r["cleaned_jd"]:
                    facts = [
                        item[k]
                        for k in ("job_title", "city", "salary_raw", "education", "experience")
                        if item[k]
                    ]
                    text = "课堂摘要 · " + " / ".join(facts)
                    if skills:
                        text += "\n岗位提及技能：" + "、".join(s["mention"] for s in skills)
                version, model = "stage_f2_real_v2", "deepseek-chat"
            else:
                url = get_source_policy("beijing_open_recruitment_jobs").base_url
                text = scrub(r["cleaned_jd"] or "")
                skills = local_skills(text, vocab, normalizer)
                version, model = "classroom_rules_v1", "local-rules"
            job = dict(source=item["source"], job_id=item["job_id"])
            row_id = put(
                db,
                "jobs",
                dict(
                    **item,
                    source_url=url,
                    detail_status="full_jd" if text else "list_only",
                    dedupe_key=hashlib.sha256(item["job_id"].encode()).hexdigest(),
                    **timestamps,
                ),
            )
            edu = normalize_education(item["education"])
            put(
                db,
                "normalized_education",
                dict(
                    **job,
                    normalization_version=EDUCATION_NORMALIZATION_VERSION,
                    education_raw=edu.education_raw,
                    education_normalized=edu.education_normalized,
                    education_source="job_list" if item["education"] else "missing",
                    normalization_reason=edu.normalization_reason,
                    **timestamps,
                ),
            )
            if not text:
                continue
            put(
                db,
                "cleaned_job_descriptions",
                dict(
                    **job,
                    cleaning_version="classroom_v1",
                    cleaning_status="clean",
                    cleaned_jd=text,
                    **timestamps,
                ),
            )
            if not skills:
                continue
            shared = dict(
                **job, job_db_id=row_id, model_requested=model, prompt_version=version, **timestamps
            )

            def mentions(kind):
                return json.dumps([s["mention"] for s in skills if s["type"] == kind], ensure_ascii=False)

            extraction = put(
                db,
                "job_extractions",
                dict(
                    **shared,
                    model_response=model,
                    status="success",
                    input_quality="clean",
                    education=item["education"],
                    professional_skills_json=mentions("professional"),
                    soft_skills_json=mentions("soft"),
                    started_at=stamp,
                    finished_at=stamp,
                ),
            )
            for s in skills:
                if s["mention"] not in text:
                    raise ValueError("Missing skill evidence")
                put(
                    db,
                    "normalized_skills",
                    dict(
                        **shared,
                        extraction_id=extraction,
                        normalization_version=NORMALIZATION_VERSION,
                        original_skill=s["mention"],
                        normalized_skill=s["name"],
                        original_skill_type=s["type"],
                        skill_type=s["type"],
                        skill_category=s["group"],
                        quality_status="accepted",
                        normalization_reason="classroom_evidence",
                    ),
                )
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid references")
        db.execute("PRAGMA user_version=1201")
        print(dict(counts), "skills", db.execute("SELECT COUNT(*) FROM normalized_skills").fetchone()[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.source, args.destination)
