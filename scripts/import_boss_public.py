"""Review or import a public snapshot captured by the collection agent."""

import argparse
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors import boss_public
from jobinsight.database_safety import prepare_database_for_import
from jobinsight.db import Database
from jobinsight.pipeline import run_collection
from jobinsight.services.education_normalization_service import (
    run_education_normalization,
)


def review(snapshot, database, apply=False):
    if not re.fullmatch("[0-9a-f]{32}", snapshot):
        raise ValueError("Invalid snapshot id")
    folder = boss_public.PUBLIC_ROOT / snapshot
    if folder.resolve().parent != boss_public.PUBLIC_ROOT.resolve():
        raise ValueError("Invalid snapshot directory")
    if not database.is_file():
        raise ValueError("Select an existing job database")
    catalog = Database(database)
    adapter = boss_public.adapter(folder)
    rows = adapter.request_page(1).records
    with catalog.connect() as db:
        if db.execute("SELECT 1 FROM data_sources WHERE dataset_type='synthetic_demo'").fetchone():
            raise ValueError("Real jobs cannot be added to a demo database")
        existing = db.execute(
            "SELECT job_id,dedupe_key,source_url FROM jobs WHERE source='boss_zhipin'"
        ).fetchall()
    ids = {r[0] for r in existing}
    signatures = {r[1] for r in existing}
    links = {r[2] for r in existing}
    jobs, details = [], []
    for row in sorted(rows, key=lambda x: not x.get("detail")):
        job = adapter.normalize(row)
        link = job.source_url
        if (
            not job.company_name
            or not job.job_title
            or not job.city
            or not link
            or not link.startswith(boss_public.BASE)
            or not boss_public.DETAIL.fullmatch(link.removeprefix(boss_public.BASE.rstrip("/")))
        ):
            raise ValueError("Unexpected public record")
        if job.job_id in ids or job.dedupe_key in signatures or link in links:
            continue
        ids.add(job.job_id)
        links.add(link)
        signatures.add(job.dedupe_key)
        jobs.append(row["list"])
        if row.get("detail"):
            details.append(row["detail"])
    report = dict(
        snapshot=snapshot,
        received=len(rows),
        skipped=len(rows) - len(jobs),
        eligible=len(jobs),
        cities=len({row["location"] for row in jobs}),
        inserted=0,
    )
    if not jobs:
        return report
    with TemporaryDirectory() as folder_name:
        scratch = Path(folder_name)
        selected = boss_public.stage(
            scratch / "checked", jobs, details, captured=rows[0]["metadata"]["scraped_at"]
        )
        trial = run_collection(selected, Database(scratch / "trial.db"))
        if trial.jobs_inserted != len(jobs):
            raise ValueError("Unexpected dry-run count")
        if apply:
            prepared = prepare_database_for_import(database)
            if not prepared["backup_created"]:
                raise ValueError("Missing backup")
            report["backup"] = prepared["backup_path"]
            report["inserted"] = run_collection(selected, catalog).jobs_inserted
            run_education_normalization(database, expected_count=len(existing) + report["inserted"])
            with catalog.connect() as db:
                if (
                    db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or db.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError("Database check failed")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    print(json.dumps(review(options.snapshot, options.database, options.apply), ensure_ascii=False, indent=2))
