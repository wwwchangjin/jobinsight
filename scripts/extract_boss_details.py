"""Explicit paid extraction of cleaned, verified new descriptions only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from jobinsight.db import Database
from jobinsight.insight.evidence import redact
from jobinsight.llm import SYSTEM_PROMPT_V2, DeepSeekClient, JobExtractor
from jobinsight.quality.jd_cleaning import CLEANING_VERSION, clean_jd_text
from jobinsight.services.f2_extraction_service import run_cleaned_extractions
from jobinsight.services.skill_normalization_service import run_skill_normalization

from scripts.import_boss_details import candidates

SOURCE = "boss_zhipin"
VERSION = "stage_f2_real_v2"


def selection(folder, database):
    batch = candidates(folder)
    with Database(database).connect() as db:
        jobs = db.execute(
            """SELECT j.job_id,j.occupation_category,j.source,c.cleaned_jd,c.quality_flags_json,c.cleaning_status,c.cleaning_version,
           (SELECT e.status FROM job_extractions e WHERE e.source=j.source AND e.job_id=j.job_id
           AND e.prompt_version=? ORDER BY e.updated_at DESC,e.id DESC LIMIT 1) AS status
           FROM jobs j JOIN cleaned_job_descriptions c ON j.source=c.source AND j.job_id=c.job_id
           WHERE j.source=? AND j.detail_status='full_jd' AND c.cleaning_version=? AND c.cleaning_status='clean'
             AND c.cleaned_jd=j.job_description ORDER BY j.id""",
            (VERSION, SOURCE, CLEANING_VERSION),
        ).fetchall()
    pending, successful = [], []
    for row in jobs:
        key = row["job_id"]
        if key not in batch or batch[key]["jd"] != row["cleaned_jd"]:
            continue
        item = dict(row)
        status = item.pop("status")
        item["quality_flags"] = json.loads(item.pop("quality_flags_json"))
        body = item["cleaned_jd"]
        if redact(body) != body or clean_jd_text(body).cleaned_jd != body:
            continue
        if status == "success":
            successful.append(item)
        elif status is None:
            pending.append(item)
    return pending, successful


def dump(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8")
    return path


def process(folder, database, limit):
    pending, done = selection(folder, database)
    print("eligible", len(pending), "already extracted", len(done), flush=True)
    records = folder / "model"
    records.mkdir(exist_ok=True)
    if limit and pending:
        client = DeepSeekClient(max_retries=0, timeout_seconds=40)
        if client.base_url not in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
            raise ValueError("Unexpected provider")
        engine = JobExtractor(
            client, system_prompt=SYSTEM_PROMPT_V2, include_job_title=False, skill_policy="v2"
        )
        count = 0
        for data in pending:
            ticket = records / (data["job_id"] + ".attempt")
            if ticket.exists():
                continue
            if len(list(records.glob("*.attempt"))) >= limit:
                break
            ticket.touch(exist_ok=False)
            source = dump(records / "input.jsonl", [data])
            result = run_cleaned_extractions(
                source,
                database,
                engine,
                source=SOURCE,
                model_requested=client.model,
                prompt_version=VERSION,
                mode="all_clean",
                retry_failed=False,
            )
            count += result.attempted
            print("calls", count, "success", result.succeeded, "tokens", result.total_tokens, flush=True)
            if result.failed and result.records[0].get("error_type") in (
                "DeepSeekAPIError",
                "MissingAPIKeyError",
            ):
                break
    pending, done = selection(folder, database)
    if done:
        report = run_skill_normalization(
            database,
            dump(records / "successful.jsonl", done),
            expected_count=len(done),
            incremental=True,
            machine_report_path=records / "stats.json",
            markdown_report_path=records / "stats.md",
        )
        print(
            "normalized",
            len(done),
            "with accepted skills",
            report["output"]["jobs_with_accepted_skills"],
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--database", type=Path, required=True)
    p.add_argument("--paid-batch-limit", type=int, choices=range(0, 51), default=0)
    a = p.parse_args()
    if not a.database.is_file():
        p.error("Missing database")
    process(a.folder, a.database, a.paid_batch_limit)
