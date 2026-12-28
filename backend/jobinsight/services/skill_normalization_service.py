from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jobinsight.db import Database
from jobinsight.models import utc_now
from jobinsight.skills import SkillNormalizer


class SkillNormalizationInputError(ValueError):
    pass


EXPECTED_F3_OCCUPATION_COUNTS = {
    "软件开发": 10,
    "金融财会": 6,
    "市场营销": 9,
    "人力资源": 10,
    "教育": 10,
    "制造工程": 10,
    "物流供应链": 9,
    "设计新媒体": 10,
}


def _loads(value: Any) -> list[str]:
    try:
        payload = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [str(item).strip() for item in payload if isinstance(item, str) and item.strip()]


def _grounding_key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).casefold()).strip()


def _snapshot(connection, table: str) -> list[tuple[Any, ...]]:
    columns = [str(row["name"]) for row in connection.execute(f"PRAGMA table_info({table})")]
    return [
        tuple(row)
        for row in connection.execute(
            f"SELECT {', '.join(chr(34) + c + chr(34) for c in columns)} FROM {table} ORDER BY id"
        )
    ]


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _load_cleaned(path: Path, *, source: str) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SkillNormalizationInputError(f"Invalid cleaned JSONL line {line_number}.") from exc
        if row.get("source") != source or row.get("cleaning_status") != "clean":
            continue
        job_id = str(row.get("job_id") or "").strip()
        cleaned_jd = str(row.get("cleaned_jd") or "").strip()
        if not job_id or not cleaned_jd:
            raise SkillNormalizationInputError(f"Cleaned JSONL line {line_number} is incomplete.")
        if job_id in records:
            raise SkillNormalizationInputError(f"Duplicate cleaned job_id: {job_id}")
        records[job_id] = row
    return records


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# JobInsight F3 技能标准化质量报告",
        "",
        f"生成时间：{report['generated_at']}",
        f"规则版本：`{report['normalization_version']}`",
        "",
        "## 输入与结果",
        "",
        f"- v2 成功抽取岗位：{report['input']['extractions']}",
        f"- 原始技能映射：{report['output']['original_skill_rows']}",
        f"- 原始技能名称（去重）：{report['output']['unique_original_skill_names']}",
        f"- accepted 岗位-标准技能映射（去重）：{report['output']['accepted_distinct_job_skill_rows']}",
        f"- accepted 标准技能词表：{report['output']['accepted_normalized_vocabulary']}",
        f"- 有技能映射的岗位：{report['output']['jobs_with_any_skill_rows']} / {report['input']['extractions']}",
        f"- 有 accepted 技能的岗位：{report['output']['jobs_with_accepted_skills']} / {report['input']['extractions']}",
        f"- accepted：{report['output']['accepted']}",
        f"- needs_review：{report['output']['needs_review']}",
        f"- filtered：{report['output']['filtered']}",
        f"- 别名或名称规范化：{report['output']['normalized_or_aliased']}",
        f"- 未在 cleaned_jd 中逐字落地：{report['output']['not_found_verbatim_in_cleaned_jd']}",
        f"- 岗位内归并/去重映射：{report['output']['deduplicated_mappings']}",
        "",
        f"统计按岗位去重，同一岗位同一标准技能只计一次。百分比仅描述当前 {report['input']['extractions']} 条完整 JD 样本。",
        "",
        "## 职业 Top 10",
        "",
    ]
    for occupation, data in report["top_skills_by_occupation"].items():
        lines.extend([
            f"### {occupation}（分母 {data['sample_size']}）",
            "",
            "| 技能 | 岗位数 | 样本频率 | 类别 |",
            "|---|---:|---:|---|",
        ])
        for item in data["items"]:
            lines.append(
                f"| {item['skill']} | {item['job_count']} | {item['frequency_percent']}% | {item['skill_category']} |"
            )
        lines.append("")
    lines.extend([
        "## 待人工复核",
        "",
        f"待复核映射共 {report['output']['needs_review']} 条。报告仅列 job_id、技能和规则原因，不包含 JD。",
        "",
        "| 职业 | job_id | 原始技能 | 标准技能 | 原因 |",
        "|---|---|---|---|---|",
    ])
    for item in report["review_items"][:80]:
        lines.append(
            f"| {item['occupation_category']} | `{item['job_id']}` | {item['original_skill']} | {item['normalized_skill']} | {item['reason']} |"
        )
    lines.extend([
        "",
        "## 局限性",
        "",
        "- 没有人工金标准，因此不报告准确率、召回率或 F1 Score。",
        "- `AI` 等上下文歧义词不会自动归并。",
        "- 调试、维护、评估等宽泛词进入待复核，不仅凭长度过滤。",
        "- 本阶段不做技能层级归并，不会把 FastAPI/Django 合并为 Python。",
        "",
    ])
    return "\n".join(lines)


def run_skill_normalization(
    database_path: str | Path,
    cleaned_jsonl: str | Path,
    *,
    source: str = "boss_zhipin",
    prompt_version: str = "stage_f2_real_v2",
    expected_count: int = 74,
    incremental: bool = False,
    machine_report_path: str | Path,
    markdown_report_path: str | Path,
) -> dict[str, Any]:
    database = Database(database_path)
    database.initialize()
    normalizer = SkillNormalizer()
    cleaned = _load_cleaned(Path(cleaned_jsonl), source=source)
    with database.connect() as connection:
        before = {table: _snapshot(connection, table) for table in ("jobs", "raw_jobs", "job_extractions")}
        rows = connection.execute(
            """
            SELECT e.id AS extraction_id, j.id AS job_db_id, e.source, e.job_id,
                   e.model_requested, e.prompt_version, j.occupation_category,
                   e.professional_skills_json, e.soft_skills_json
            FROM job_extractions AS e
            JOIN jobs AS j ON j.source=e.source AND j.job_id=e.job_id
            WHERE e.source=? AND e.prompt_version=? AND e.status='success'
              AND j.detail_status='full_jd'
            ORDER BY j.occupation_category, e.job_id
            """,
            (source, prompt_version),
        ).fetchall()
    if incremental:
        rows = [row for row in rows if row["job_id"] in cleaned]
    if len(rows) != expected_count:
        raise SkillNormalizationInputError(
            f"Expected {expected_count} successful full_jd extractions, found {len(rows)}."
        )
    row_ids = {str(row["job_id"]) for row in rows}
    if row_ids != set(cleaned):
        raise SkillNormalizationInputError(
            "F1 cleaned job_ids and F2 successful extraction job_ids do not match."
        )
    actual_occupation_counts = Counter(str(row["occupation_category"]) for row in rows)
    if (
        source == "boss_zhipin"
        and prompt_version == "stage_f2_real_v2"
        and not incremental
        and expected_count == 74
        and dict(actual_occupation_counts) != EXPECTED_F3_OCCUPATION_COUNTS
    ):
        raise SkillNormalizationInputError(
            "F3 occupation denominators do not match the validated 74-record scope: "
            f"{dict(actual_occupation_counts)}"
        )

    prepared: list[dict[str, Any]] = []
    for row in rows:
        job_results = []
        for skill_type, field in (
            ("professional", "professional_skills_json"),
            ("soft", "soft_skills_json"),
        ):
            for skill in _loads(row[field]):
                result = normalizer.normalize(skill, skill_type)
                job_results.append(result)
        types_by_name: dict[str, set[str]] = defaultdict(set)
        for result in job_results:
            types_by_name[result.normalized_skill.casefold()].add(result.original_skill_type)
        for result in job_results:
            reason = result.normalization_reason
            grounded = _grounding_key(result.original_skill) in _grounding_key(
                str(cleaned[str(row["job_id"])]["cleaned_jd"])
            )
            quality_status = result.quality_status
            if not grounded:
                reason += ";not_found_verbatim_in_cleaned_jd"
                if quality_status == "accepted":
                    quality_status = "needs_review"
            if len(types_by_name[result.normalized_skill.casefold()]) > 1:
                reason += ";cross_type_duplicate_deduped_in_statistics"
            prepared.append(
                {
                    "extraction_id": int(row["extraction_id"]),
                    "job_db_id": int(row["job_db_id"]),
                    "source": str(row["source"]),
                    "job_id": str(row["job_id"]),
                    "model_requested": str(row["model_requested"]),
                    "prompt_version": str(row["prompt_version"]),
                    "occupation_category": str(row["occupation_category"]),
                    "original_skill": result.original_skill,
                    "normalized_skill": result.normalized_skill,
                    "original_skill_type": result.original_skill_type,
                    "skill_type": result.skill_type,
                    "skill_category": result.skill_category,
                    "quality_status": quality_status,
                    "normalization_reason": reason,
                    "grounded_verbatim": grounded,
                }
            )

    now = utc_now()
    with database.connect() as connection:
        if incremental:
            connection.executemany(
                "DELETE FROM normalized_skills WHERE source=? AND prompt_version=? AND normalization_version=? AND job_id=?",
                [(source, prompt_version, normalizer.version, identifier) for identifier in cleaned],
            )
        else:
            connection.execute(
                "DELETE FROM normalized_skills WHERE source=? AND prompt_version=? AND normalization_version=?",
                (source, prompt_version, normalizer.version),
            )
        for job_id, item in cleaned.items():
            connection.execute(
                """
                INSERT INTO cleaned_job_descriptions (
                    source, job_id, cleaning_version, cleaning_status, cleaned_jd,
                    quality_flags_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, job_id, cleaning_version) DO UPDATE SET
                    cleaning_status=excluded.cleaning_status,
                    cleaned_jd=excluded.cleaned_jd,
                    quality_flags_json=excluded.quality_flags_json,
                    updated_at=excluded.updated_at
                """,
                (
                    source, job_id, str(item.get("cleaning_version") or "unknown"),
                    "clean", str(item["cleaned_jd"]),
                    json.dumps(item.get("quality_flags") or [], ensure_ascii=False),
                    now, now,
                ),
            )
        connection.executemany(
            """
            INSERT INTO normalized_skills (
                job_db_id, extraction_id, source, job_id, model_requested,
                prompt_version, normalization_version, original_skill,
                normalized_skill, original_skill_type, skill_type, skill_category,
                quality_status, normalization_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item["job_db_id"], item["extraction_id"], item["source"], item["job_id"],
                    item["model_requested"], item["prompt_version"], normalizer.version,
                    item["original_skill"], item["normalized_skill"], item["original_skill_type"],
                    item["skill_type"], item["skill_category"], item["quality_status"],
                    item["normalization_reason"], now, now,
                )
                for item in prepared
            ],
        )

    nonfiltered_keys = {
        (item["job_id"], item["normalized_skill"].casefold(), item["skill_type"])
        for item in prepared if item["quality_status"] != "filtered"
    }
    accepted_keys = {
        (item["job_id"], item["normalized_skill"].casefold(), item["skill_type"])
        for item in prepared if item["quality_status"] == "accepted"
    }
    status_counts = Counter(item["quality_status"] for item in prepared)
    category_counts = Counter(item["skill_category"] for item in prepared if item["quality_status"] != "filtered")
    top: dict[str, Any] = {}
    for occupation in sorted({item["occupation_category"] for item in prepared}):
        occupation_jobs = {str(row["job_id"]) for row in rows if str(row["occupation_category"]) == occupation}
        per_skill_jobs: dict[tuple[str, str], set[str]] = defaultdict(set)
        for item in prepared:
            if item["occupation_category"] != occupation or item["quality_status"] != "accepted":
                continue
            per_skill_jobs[(item["normalized_skill"], item["skill_category"])].add(item["job_id"])
        ordered = sorted(per_skill_jobs.items(), key=lambda pair: (-len(pair[1]), pair[0][0].casefold()))[:10]
        top[occupation] = {
            "sample_size": len(occupation_jobs),
            "items": [
                {
                    "skill": skill,
                    "skill_category": category,
                    "job_count": len(job_ids),
                    "frequency_percent": round(len(job_ids) * 100 / len(occupation_jobs), 1),
                }
                for (skill, category), job_ids in ordered
            ],
        }
    audit_sample = []
    for occupation in sorted(top):
        for job_id in sorted({item["job_id"] for item in prepared if item["occupation_category"] == occupation})[:2]:
            items = [item for item in prepared if item["job_id"] == job_id]
            audit_sample.append({
                "occupation_category": occupation,
                "job_id": job_id,
                "accepted": sum(item["quality_status"] == "accepted" for item in items),
                "needs_review": sum(item["quality_status"] == "needs_review" for item in items),
                "filtered": sum(item["quality_status"] == "filtered" for item in items),
            })
    with database.connect() as connection:
        after = {table: _snapshot(connection, table) for table in ("jobs", "raw_jobs", "job_extractions")}
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "source": source,
        "prompt_version": prompt_version,
        "normalization_version": normalizer.version,
        "input": {"extractions": len(rows), "cleaned_jds": len(cleaned)},
        "output": {
            "original_skill_rows": len(prepared),
            "unique_original_skill_names": len({item["original_skill"].casefold() for item in prepared}),
            "accepted_distinct_job_skill_rows": len(accepted_keys),
            "accepted_normalized_vocabulary": len({item["normalized_skill"].casefold() for item in prepared if item["quality_status"] == "accepted"}),
            "jobs_with_any_skill_rows": len({item["job_id"] for item in prepared}),
            "jobs_with_accepted_skills": len({item["job_id"] for item in prepared if item["quality_status"] == "accepted"}),
            "accepted": status_counts["accepted"],
            "needs_review": status_counts["needs_review"],
            "filtered": status_counts["filtered"],
            "normalized_or_aliased": sum("alias_or_name_normalized" in item["normalization_reason"] for item in prepared),
            "not_found_verbatim_in_cleaned_jd": sum(not item["grounded_verbatim"] for item in prepared),
            "deduplicated_mappings": (
                len([item for item in prepared if item["quality_status"] != "filtered"])
                - len(nonfiltered_keys)
            ),
            "category_counts": dict(sorted(category_counts.items())),
        },
        "top_skills_by_occupation": top,
        "review_items": [
            {
                "occupation_category": item["occupation_category"],
                "job_id": item["job_id"],
                "original_skill": item["original_skill"],
                "normalized_skill": item["normalized_skill"],
                "reason": item["normalization_reason"],
            }
            for item in prepared if item["quality_status"] == "needs_review"
        ],
        "audit_sample": audit_sample,
        "data_protection": {table + "_unchanged": before[table] == after[table] for table in before},
        "deepseek_calls": 0,
    }
    _atomic_write(Path(machine_report_path), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    _atomic_write(Path(markdown_report_path), _markdown(report))
    return report


__all__ = ["SkillNormalizationInputError", "run_skill_normalization"]
