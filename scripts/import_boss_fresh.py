"""Import only new positions whose matching detail passed the authenticated collector."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from jobinsight.collectors.boss_automation import BossExecutionSettings
from jobinsight.collectors.boss_public import BASE, DETAIL
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector
from jobinsight.config import get_source_policy
from jobinsight.database_safety import prepare_database_for_import
from jobinsight.db import Database
from jobinsight.dedupe import content_fingerprint
from jobinsight.education import EDUCATION_NORMALIZATION_VERSION, normalize_education
from jobinsight.insight.evidence import redact
from jobinsight.models import utc_now
from jobinsight.quality.jd_cleaning import CLEANING_VERSION, clean_jd_text

from scripts.collect_boss_fresh import group, norm, signature


def verified(folder):
    listing = folder / "queue.json"
    jobs = json.loads(listing.read_text(encoding="utf8"))["jobs"]
    lookup = {j["job_id"]: j for j in jobs}
    if len(lookup) != len(jobs):
        raise ValueError("Duplicate queue identifier")
    adapter = BossZhipinJSONCollector(listing, policy=get_source_policy("boss_zhipin"))
    for f in sorted((folder / "checked").glob("*.json")):
        item = json.loads(f.read_text(encoding="utf8"))
        key = item["job_id"]
        j = lookup[key].copy()
        url = j["job_link"]
        if (
            f.stem != key
            or url != item["job_link"]
            or not url.startswith(BASE)
            or not DETAIL.fullmatch(url.removeprefix(BASE.rstrip("/")))
            or key != hashlib.md5(url.encode(), usedforsecurity=False).hexdigest()[:16]
            or item["title"] != j["title"]
            or item["company"] != j["company"]
            or item["location"] != j["location"]
        ):
            raise ValueError("Job identity mismatch")
        clean = clean_jd_text(item.get("jd"))
        body = redact(clean.cleaned_jd)
        if clean.cleaning_status != "clean" or len(norm(body)) < 95 or body != item["jd"]:
            raise ValueError("Missing, incomplete or unredacted description")
        j["occupation_category"] = group(j["title"])
        when = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat()
        raw = dict(
            job_id=key, list=j, detail=item, metadata=dict(acquisition="authenticated_new", scraped_at=when)
        )
        job = adapter.normalize(raw)
        if (
            not all((job.job_title, job.company_name, job.city, job.job_description))
            or job.detail_status != "full_jd"
            or job.source_url != url
        ):
            raise ValueError("Incomplete job after normalization")
        # Preserve the line boundaries of the cleaned description for evidence and skill matching.
        job.job_description = body
        yield raw, job, clean


def select(db, items):
    old = db.execute(
        "SELECT job_id,source_url,company_name,job_title,city,job_description FROM jobs"
    ).fetchall()
    known = {r[0] for r in old}
    urls = {r[1] for r in old}
    names = {signature(*tuple(r)[2:5]) for r in old}
    bodies = {norm(r[5]) for r in old if r[5]}
    for raw, job, clean in items:
        name = signature(job.company_name, job.job_title, job.city)
        body = norm(job.job_description)
        if job.job_id in known or job.source_url in urls or name in names or body in bodies:
            continue
        known.add(job.job_id)
        urls.add(job.source_url)
        names.add(name)
        bodies.add(body)
        yield raw, job, clean


def insert(db, batch, source_id, *, source="boss_zhipin", origin="https://www.zhipin.com/job_detail/"):
    if (
        any(job.source != source for _, job, _ in batch)
        or not db.execute(
            "SELECT id FROM data_sources WHERE id=? AND name=? AND display_allowed=1", (source_id, source)
        ).fetchone()
    ):
        raise ValueError("Batch source mismatch")
    run = uuid4().hex
    now = utc_now()
    db.execute(
        """INSERT INTO collection_runs (id,source_id,started_at,status,request_url) VALUES
                    (?,?,?,'running',?)""",
        (run, source_id, now, origin),
    )
    for raw, job, clean in batch:
        cursor = db.execute(
            """INSERT INTO raw_jobs (source_id,collection_run_id,source_record_id,source_url,
            fetched_at,raw_payload,content_fingerprint,quality_status) VALUES (?,?,?,?,?,?,?,'clean')""",
            (
                source_id,
                run,
                job.job_id,
                job.source_url,
                job.collected_at,
                json.dumps(raw, ensure_ascii=False),
                content_fingerprint(raw),
            ),
        )
        fields = job.as_dict()
        fields.update(
            raw_job_id=cursor.lastrowid,
            created_at=now,
            updated_at=now,
            missing_fields_json=json.dumps(fields.pop("missing_fields"), ensure_ascii=False),
        )
        db.execute(
            f"INSERT INTO jobs ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
            tuple(fields.values()),
        )
        db.execute(
            """INSERT INTO cleaned_job_descriptions (source,job_id,cleaning_version,cleaning_status,
          cleaned_jd,quality_flags_json,created_at,updated_at) VALUES (?,?,?,'clean',?,?,?,?)""",
            (
                source,
                job.job_id,
                CLEANING_VERSION,
                job.job_description,
                json.dumps(clean.quality_flags),
                now,
                now,
            ),
        )
        edu = normalize_education(job.education)
        db.execute(
            """INSERT INTO normalized_education (source,job_id,normalization_version,education_raw,
          education_normalized,education_source,normalization_reason,created_at,updated_at) VALUES
          (?,?,?,?,?,?,?,?,?)""",
            (
                source,
                job.job_id,
                EDUCATION_NORMALIZATION_VERSION,
                edu.education_raw,
                edu.education_normalized,
                "job_list" if job.education else "missing",
                edu.normalization_reason,
                now,
                now,
            ),
        )
    n = len(batch)
    db.execute(
        """UPDATE collection_runs SET finished_at=?,status='success',pages_attempted=?,
      items_fetched=?,raw_inserted=?,jobs_inserted=? WHERE id=?""",
        (utc_now(), n if source == "boss_zhipin" else 0, n, n, n, run),
    )
    check = db.execute(
        """SELECT count(*) FROM jobs j JOIN raw_jobs r ON j.raw_job_id=r.id
        JOIN cleaned_job_descriptions c ON c.job_id=j.job_id AND c.source=j.source
        WHERE r.collection_run_id=? AND j.detail_status='full_jd' AND length(j.job_description)>0
        AND j.job_description=c.cleaned_jd AND c.cleaning_status='clean'""",
        (run,),
    ).fetchone()[0]
    if (
        check != n
        or db.execute("PRAGMA foreign_key_check").fetchone()
        or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
    ):
        raise ValueError("Integrity check failed")


def review(folder, database, apply=False):
    BossExecutionSettings.load().require_existing_json_processing()
    if not database.is_file():
        raise ValueError("Missing catalog")
    catalog = Database(database)
    candidates = list(verified(folder))
    with catalog.connect() as db:
        source = db.execute(
            "SELECT id FROM data_sources WHERE name='boss_zhipin' AND display_allowed=1"
        ).fetchone()
        if (
            source is None
            or db.execute("SELECT 1 FROM data_sources WHERE dataset_type='synthetic_demo'").fetchone()
        ):
            raise ValueError("Select the real local BOSS catalog")
        eligible = list(select(db, candidates))
    result = dict(verified=len(candidates), eligible=len(eligible), inserted=0)
    if apply and eligible:
        result["backup"] = prepare_database_for_import(database)["backup_path"]
        if not result["backup"]:
            raise ValueError("Missing backup")
        with catalog.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = list(select(db, eligible))
            if len(current) != len(eligible):
                raise ValueError("Catalog changed after preflight")
            insert(db, current, source[0])
            result["inserted"] = len(current)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--database", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    print(json.dumps(review(a.folder, a.database, a.apply), ensure_ascii=False))
