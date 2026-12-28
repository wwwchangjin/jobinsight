from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jobinsight.db import Database
from jobinsight.education import (
    EDUCATION_CATEGORIES,
    EDUCATION_NORMALIZATION_VERSION,
    normalize_education,
)
from jobinsight.models import utc_now


class EducationNormalizationInputError(ValueError):
    pass


def _snapshot(connection, table: str) -> list[tuple[Any, ...]]:
    columns = [str(row["name"]) for row in connection.execute(f"PRAGMA table_info({table})")]
    return [
        tuple(row)
        for row in connection.execute(
            f"SELECT {', '.join(chr(34) + value + chr(34) for value in columns)} "
            f"FROM {table} ORDER BY id"
        )
    ]


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# JobInsight 2.1 学历标准化报告",
        "",
        f"生成时间：{report['generated_at']}",
        f"规则版本：`{report['normalization_version']}`",
        "",
        "## 标准化规则",
        "",
        "- 空值或空字符串 → 未标注",
        "- 明确不限学历 → 学历不限",
        "- 大专、专科、高职、Associate degree → 大专",
        "- 本科、学士、Bachelor's degree → 本科",
        "- 硕士、Master's degree → 硕士",
        "- 博士、Doctoral degree、PhD → 博士",
        "- 仅含 985、211、双一流等院校层次或无法可靠判断最低门槛 → 其他",
        "",
        "复合条件按明确出现的最低学历门槛归类；原始学历字段未被覆盖。",
        "",
        "## 标准化后分布",
        "",
        "| 类别 | 岗位数 |",
        "|---|---:|",
    ]
    for category in EDUCATION_CATEGORIES:
        lines.append(f"| {category} | {report['normalized_distribution'][category]} |")
    lines.extend([
        "",
        f"合计：{report['total_jobs']}。",
        "",
        "## 待人工复核",
        "",
        f"归入“其他”的记录：{len(report['other_items'])} 条。",
        "",
        "| job_id | 原始学历 | 原因 |",
        "|---|---|---|",
    ])
    for item in report["other_items"]:
        lines.append(
            f"| `{item['job_id']}` | {item['education_raw']} | {item['reason']} |"
        )
    lines.extend([
        "",
        "## 数据保护",
        "",
        f"- jobs 未改变：{report['data_protection']['jobs_unchanged']}",
        f"- raw_jobs 未改变：{report['data_protection']['raw_jobs_unchanged']}",
        f"- job_extractions 未改变：{report['data_protection']['job_extractions_unchanged']}",
        "- DeepSeek 调用：0",
        "",
    ])
    return "\n".join(lines)


def run_education_normalization(
    database_path: str | Path,
    *,
    source: str = "boss_zhipin",
    expected_count: int | None = None,
    machine_report_path: str | Path | None = None,
    markdown_report_path: str | Path | None = None,
) -> dict[str, Any]:
    database = Database(database_path)
    database.initialize()
    with database.connect() as connection:
        before = {
            table: _snapshot(connection, table)
            for table in ("jobs", "raw_jobs", "job_extractions")
        }
        rows = connection.execute(
            """
            SELECT j.source, j.job_id, j.education AS job_education,
                   e.education AS extracted_education
            FROM jobs AS j
            LEFT JOIN job_extractions AS e ON e.id = (
                SELECT e2.id FROM job_extractions AS e2
                WHERE e2.source=j.source AND e2.job_id=j.job_id
                  AND e2.prompt_version='stage_f2_real_v2' AND e2.status='success'
                ORDER BY e2.updated_at DESC, e2.id DESC LIMIT 1
            )
            WHERE j.source=?
            ORDER BY j.job_id
            """,
            (source,),
        ).fetchall()
    if expected_count is not None and len(rows) != expected_count:
        raise EducationNormalizationInputError(
            f"Expected {expected_count} jobs for {source!r}, found {len(rows)}."
        )

    prepared: list[dict[str, Any]] = []
    raw_distribution: Counter[str] = Counter()
    for row in rows:
        extracted = str(row["extracted_education"] or "").strip()
        listed = str(row["job_education"] or "").strip()
        if extracted:
            raw, education_source = extracted, "f2_extraction"
        elif listed:
            raw, education_source = listed, "job_list"
        else:
            raw, education_source = None, "missing"
        result = normalize_education(raw)
        raw_distribution[raw or "未标注"] += 1
        prepared.append(
            {
                "source": str(row["source"]),
                "job_id": str(row["job_id"]),
                "education_raw": result.education_raw,
                "education_normalized": result.education_normalized,
                "education_source": education_source,
                "normalization_reason": result.normalization_reason,
            }
        )

    now = utc_now()
    with database.connect() as connection:
        connection.execute(
            "DELETE FROM normalized_education WHERE source=? AND normalization_version=?",
            (source, EDUCATION_NORMALIZATION_VERSION),
        )
        connection.executemany(
            """
            INSERT INTO normalized_education (
                source, job_id, normalization_version, education_raw,
                education_normalized, education_source, normalization_reason,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item["source"], item["job_id"], EDUCATION_NORMALIZATION_VERSION,
                    item["education_raw"], item["education_normalized"],
                    item["education_source"], item["normalization_reason"], now, now,
                )
                for item in prepared
            ],
        )

    normalized_counts = Counter(item["education_normalized"] for item in prepared)
    with database.connect() as connection:
        after = {
            table: _snapshot(connection, table)
            for table in ("jobs", "raw_jobs", "job_extractions")
        }
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "source": source,
        "normalization_version": EDUCATION_NORMALIZATION_VERSION,
        "total_jobs": len(prepared),
        "raw_distribution": dict(sorted(raw_distribution.items())),
        "raw_distinct_labels": len(raw_distribution),
        "normalized_distribution": {
            category: normalized_counts[category] for category in EDUCATION_CATEGORIES
        },
        "other_items": [
            {
                "job_id": item["job_id"],
                "education_raw": item["education_raw"],
                "reason": item["normalization_reason"],
            }
            for item in prepared if item["education_normalized"] == "其他"
        ],
        "data_protection": {
            f"{table}_unchanged": before[table] == after[table]
            for table in before
        },
        "deepseek_calls": 0,
    }
    if sum(report["normalized_distribution"].values()) != len(prepared):
        raise AssertionError("Normalized education distribution does not cover all jobs.")
    if machine_report_path:
        _atomic_write(
            Path(machine_report_path),
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        )
    if markdown_report_path:
        _atomic_write(Path(markdown_report_path), _markdown(report))
    return report


__all__ = ["EducationNormalizationInputError", "run_education_normalization"]
