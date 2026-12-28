"""Validate existing job links and enrich list-only rows in one backed-up transaction."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from jobinsight.cleaning import assess_quality, parse_salary
from jobinsight.collectors.boss_automation import BossExecutionSettings
from jobinsight.database_safety import prepare_database_for_import
from jobinsight.db import Database
from jobinsight.dedupe import content_fingerprint, job_dedupe_key
from jobinsight.insight.evidence import redact
from jobinsight.models import utc_now
from jobinsight.quality.jd_cleaning import CLEANING_VERSION, clean_jd_text


def candidates(folder):
    probe = folder / "probe-output.json"
    records = json.loads(probe.read_text(encoding="utf-8")) if probe.is_file() else []
    records.extend(
        json.loads(f.read_text(encoding="utf-8")) for f in sorted((folder / "checked").glob("*.json"))
    )
    results = {}
    for r in records:
        key = r["job_id"]
        if key in results:
            raise ValueError("Repeated job identifier")
        clean = clean_jd_text(r.get("jd"))
        if clean.cleaning_status != "clean":
            continue
        results[key] = dict(
            job_id=key,
            job_link=r["job_link"],
            jd=redact(clean.cleaned_jd),
            salary=r.get("salary"),
            flags=list(clean.quality_flags),
        )
    return results


def apply_batch(folder, database, apply=False):
    BossExecutionSettings.load().require_existing_json_processing()
    if not database.is_file():
        raise ValueError("Missing catalog")
    catalog = Database(database)
    batch = candidates(folder)
    with catalog.connect() as db:
        records = {r["job_id"]: dict(r) for r in db.execute("SELECT * FROM jobs WHERE source='boss_zhipin'")}
        source_id = db.execute("SELECT id FROM data_sources WHERE name='boss_zhipin'").fetchone()[0]
        for key, data in batch.items():
            if key not in records or records[key]["source_url"] != data["job_link"]:
                raise ValueError("Unexpected job or URL changed")
    incoming = [
        data
        for key, data in batch.items()
        if records[key]["detail_status"] == "list_only" and not records[key]["job_description"]
    ]
    stats = dict(accepted=len(batch), eligible=len(incoming), updated=0, salaries=0)
    if not apply or not incoming:
        return stats
    stats["backup"] = prepare_database_for_import(database)["backup_path"]
    if not stats["backup"]:
        raise RuntimeError("Backup unavailable")
    run = uuid4().hex
    stamp = utc_now()
    with catalog.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO collection_runs (id,source_id,started_at,status,request_url)
                    VALUES (?,?,?,'running','https://www.zhipin.com/job_detail/')""",
            (run, source_id, stamp),
        )
        for data in incoming:
            key = data["job_id"]
            row = records[key]
            raw = db.execute(
                """INSERT INTO raw_jobs (source_id,collection_run_id,source_record_id,source_url,fetched_at,raw_payload,content_fingerprint,quality_status)
                      VALUES (?,?,?,?,?,?,?,?)""",
                (
                    source_id,
                    run,
                    key,
                    row["source_url"],
                    stamp,
                    json.dumps(
                        {"detail": data, "metadata": {"acquisition": "authenticated_detail"}},
                        ensure_ascii=False,
                    ),
                    content_fingerprint(data),
                    "clean",
                ),
            )
            if not row["salary_raw"] and data["salary"]:
                salary = parse_salary(data["salary"])
                if salary.minimum is not None and salary.maximum is not None:
                    row.update(
                        salary_raw=salary.raw,
                        salary_min=salary.minimum,
                        salary_max=salary.maximum,
                        salary_period=salary.period or "month",
                        salary_months=salary.months,
                    )
                    stats["salaries"] += 1
            row.update(job_description=data["jd"], raw_job_id=raw.lastrowid, stamp=stamp)
            row["quality_status"], missing = assess_quality(row)
            row["missing"] = json.dumps(missing, ensure_ascii=False)
            row["dedupe_key"] = job_dedupe_key(
                row["company_name"], row["job_title"], row["province"], row["city"], data["jd"]
            )
            changed = db.execute(
                """UPDATE jobs SET job_description=:job_description,detail_status='full_jd',
                      salary_raw=:salary_raw,salary_min=:salary_min,salary_max=:salary_max,
                      salary_period=:salary_period,salary_months=:salary_months,quality_status=:quality_status,
                      missing_fields_json=:missing,dedupe_key=:dedupe_key,updated_at=:stamp,raw_job_id=:raw_job_id
                      WHERE id=:id AND job_id=:job_id AND source='boss_zhipin' AND source_url=:source_url
                      AND detail_status='list_only' AND COALESCE(job_description,'')='' AND updated_at=:updated_at""",
                row,
            )
            if changed.rowcount != 1:
                raise RuntimeError("Job changed since preflight")
            db.execute(
                """INSERT INTO cleaned_job_descriptions
                      (source,job_id,cleaning_version,cleaning_status,cleaned_jd,quality_flags_json,created_at,updated_at)
                      VALUES ('boss_zhipin',?,?,'clean',?,?,?,?)""",
                (key, CLEANING_VERSION, data["jd"], json.dumps(data["flags"]), stamp, stamp),
            )
            stats["updated"] += 1
        n = stats["updated"]
        db.execute(
            """UPDATE collection_runs SET status='success',finished_at=?,pages_attempted=?,items_fetched=?,raw_inserted=? WHERE id=?""",
            (utc_now(), n, n, n, run),
        )
        if (
            db.execute("PRAGMA foreign_key_check").fetchone()
            or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        ):
            raise RuntimeError("Integrity check failed")
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--database", required=True, type=Path)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    print(json.dumps(apply_batch(a.folder, a.database, a.apply), ensure_ascii=False))
