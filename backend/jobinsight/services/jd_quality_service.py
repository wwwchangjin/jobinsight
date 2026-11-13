from __future__ import annotations

import json
import re
import sqlite3
import statistics
import contextlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jobinsight.quality import CLEANING_VERSION, clean_jd_text
from jobinsight.quality.jd_cleaning import REVIEW_FLAGS


OCCUPATION_HINTS = {
    "软件开发": ("python", "java", "开发工程师", "软件工程师", "后端", "前端", "程序员"),
    "金融财会": ("会计", "财务", "出纳", "审计", "税务"),
    "市场营销": ("市场", "销售", "营销", "商务拓展", "客户经理"),
    "人力资源": ("人力资源", "招聘", "hr", "薪酬", "员工关系"),
    "教育": ("教师", "老师", "讲师", "教务", "课程顾问", "班主任"),
    "制造工程": ("机械", "质量工程师", "制造", "工艺", "设备工程师"),
    "物流供应链": ("物流", "采购", "供应链", "仓储", "运输"),
    "设计新媒体": ("平面设计", "设计师", "新媒体", "内容运营", "短视频"),
}


def _read_only_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def _length_statistics(values: list[int]) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "minimum": None,
            "p25": None,
            "median": None,
            "p75": None,
            "maximum": None,
            "mean": None,
        }
    ordered = sorted(values)
    if len(ordered) == 1:
        p25 = p75 = ordered[0]
    else:
        quartiles = statistics.quantiles(ordered, n=4, method="inclusive")
        p25, p75 = quartiles[0], quartiles[2]
    return {
        "count": len(ordered),
        "minimum": min(ordered),
        "p25": p25,
        "median": statistics.median(ordered),
        "p75": p75,
        "maximum": max(ordered),
        "mean": round(statistics.mean(ordered), 1),
    }


def _canonical_title(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "").casefold())


def _occupation_flag(category: str, title: str) -> str | None:
    if category not in OCCUPATION_HINTS:
        return "unknown_occupation_category"
    normalized = _canonical_title(title)
    target_matches = any(
        _canonical_title(hint) in normalized for hint in OCCUPATION_HINTS[category]
    )
    if target_matches:
        return None
    conflicting = [
        other
        for other, hints in OCCUPATION_HINTS.items()
        if other != category
        and any(_canonical_title(hint) in normalized for hint in hints)
    ]
    return "occupation_category_anomaly" if len(conflicting) == 1 else None


def _raw_keyword_sets(
    connection: sqlite3.Connection, source: str
) -> dict[str, set[str]]:
    keyword_sets: dict[str, set[str]] = defaultdict(set)
    rows = connection.execute(
        """
        SELECT r.source_record_id, r.raw_payload
        FROM raw_jobs AS r
        JOIN data_sources AS d ON d.id=r.source_id
        WHERE d.name=?
        """,
        (source,),
    )
    for row in rows:
        try:
            payload = json.loads(str(row["raw_payload"]))
        except (json.JSONDecodeError, TypeError):
            continue
        metadata = payload.get("metadata") if isinstance(payload, dict) else None
        keyword = (
            str(metadata.get("keyword") or "").strip()
            if isinstance(metadata, dict)
            else ""
        )
        if keyword:
            keyword_sets[str(row["source_record_id"])].add(keyword)
    return keyword_sets


def _snapshot(connection: sqlite3.Connection, table: str) -> list[tuple[Any, ...]]:
    columns = [str(row["name"]) for row in connection.execute(f"PRAGMA table_info({table})")]
    quoted = ", ".join(f'"{column}"' for column in columns)
    return [
        tuple(row)
        for row in connection.execute(f"SELECT {quoted} FROM {table} ORDER BY id")
    ]


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _markdown(report: dict[str, Any], cleaned_path: Path) -> str:
    lines = [
        "# BOSS 真实 JD 数据质量报告",
        "",
        f"生成时间：{report['generated_at']}",
        f"清洗版本：`{report['cleaning_version']}`",
        "",
        "## 输入规模",
        "",
        f"- 数据来源：`{report['source']}`",
        f"- 岗位总数：{report['input']['jobs_total']}",
        f"- full_jd：{report['input']['full_jd']}",
        f"- list_only：{report['input']['list_only']}",
        f"- 清洗输出：{report['output']['records']}",
        "",
        "## 职业分布",
        "",
        "| 职业类别 | 岗位总数 | full_jd |",
        "|---|---:|---:|",
    ]
    for row in report["input"]["occupation_distribution"]:
        lines.append(
            f"| {row['occupation_category']} | {row['jobs_total']} | {row['full_jd']} |"
        )
    original = report["quality"]["original_length"]
    cleaned = report["quality"]["cleaned_length"]
    lines.extend(
        [
            "",
            "## JD 长度与清洗变化",
            "",
            "| 指标 | 原始 JD | 清洗后 JD |",
            "|---|---:|---:|",
            f"| 最小值 | {original['minimum']} | {cleaned['minimum']} |",
            f"| P25 | {original['p25']} | {cleaned['p25']} |",
            f"| 中位数 | {original['median']} | {cleaned['median']} |",
            f"| P75 | {original['p75']} | {cleaned['p75']} |",
            f"| 最大值 | {original['maximum']} | {cleaned['maximum']} |",
            f"| 平均值 | {original['mean']} | {cleaned['mean']} |",
            f"| 总字符数 | {report['quality']['original_characters']} | {report['quality']['cleaned_characters']} |",
            "",
            "## 质量结果",
            "",
            f"- clean：{report['output']['clean']}",
            f"- needs_review：{report['output']['needs_review']}",
            f"- 空 JD：{report['quality']['empty_jd']}",
            f"- 疑似截断：{report['quality']['suspected_truncation']}",
            f"- 异常字符：{report['quality']['abnormal_characters']}",
            f"- HTML 清理记录：{report['noise']['html_records']}",
            f"- script/style 清理记录：{report['noise']['script_style_records']}",
            f"- 页面噪声清理记录：{report['noise']['page_noise_records']}",
            "",
            "## 联系方式脱敏",
            "",
            f"- 手机：{report['contacts']['mobile_phone']}",
            f"- 固话：{report['contacts']['landline_phone']}",
            f"- 邮箱：{report['contacts']['email']}",
            f"- 微信号：{report['contacts']['wechat']}",
            f"- QQ：{report['contacts']['qq']}",
            f"- 需人工判断的联系方式记录：{report['contacts']['ambiguous_records']}",
            "",
            "报告和日志只记录数量，不包含原始联系方式或完整 JD。",
            "",
            "## 重复与分类检查",
            "",
            f"- JD 内重复段落记录：{report['duplicates']['internal_repetition_records']}",
            f"- 跨岗位完全重复 JD 组：{report['duplicates']['exact_duplicate_groups']}",
            f"- 跨岗位完全重复 JD 涉及记录：{report['duplicates']['exact_duplicate_records']}",
            f"- 多关键词采集的同一岗位：{report['duplicates']['multi_keyword_jobs']}",
            f"- 职业分类异常：{report['classification']['anomaly_records']}",
            f"- 未知职业类别：{report['classification']['unknown_category_records']}",
            "",
            "重复检测只添加质量标记，没有删除岗位记录。职业异常采用保守的标题明确冲突规则，未命中本职业提示词本身不会被判为异常。",
            "",
            "## 原始数据保护",
            "",
            f"- jobs 业务行未改变：{str(report['data_protection']['jobs_rows_unchanged']).lower()}",
            f"- raw_jobs 行未改变：{str(report['data_protection']['raw_rows_unchanged']).lower()}",
            f"- DeepSeek 调用次数：{report['deepseek_calls']}",
            "",
            "## F2 输入",
            "",
            f"标准化输入文件：`{cleaned_path.as_posix()}`",
            "",
            "F2 应逐行读取 JSONL，以 `source + job_id` 作为稳定关联键，并将 `cleaned_jd` 作为模型输入。`needs_review` 记录应先人工复核或在 F2 中显式跳过；不得回退读取原始 JD 来绕过质量标记。",
            "",
        ]
    )
    return "\n".join(lines)


def run_jd_quality_pipeline(
    database_path: str | Path,
    output_directory: str | Path,
    *,
    source: str = "boss_zhipin",
) -> dict[str, Any]:
    database = Path(database_path).resolve()
    output_dir = Path(output_directory).resolve()
    cleaned_path = output_dir / "cleaned_jds.jsonl"
    json_report_path = output_dir / "quality_report.json"
    markdown_report_path = output_dir / "quality_report.md"

    with contextlib.closing(_read_only_connection(database)) as connection:
        before_jobs = _snapshot(connection, "jobs")
        before_raw = _snapshot(connection, "raw_jobs")
        rows = connection.execute(
            """
            SELECT source, job_id, occupation_category, job_title,
                   company_name, city, job_description, detail_status
            FROM jobs
            WHERE source=? AND detail_status='full_jd'
            ORDER BY job_id
            """,
            (source,),
        ).fetchall()
        total = int(
            connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE source=?", (source,)
            ).fetchone()[0]
        )
        distribution = [
            {
                "occupation_category": str(row["occupation_category"] or "未分类"),
                "jobs_total": int(row["jobs_total"]),
                "full_jd": int(row["full_jd"] or 0),
            }
            for row in connection.execute(
                """
                SELECT occupation_category, COUNT(*) AS jobs_total,
                       SUM(CASE WHEN detail_status='full_jd' THEN 1 ELSE 0 END) AS full_jd
                FROM jobs WHERE source=?
                GROUP BY occupation_category ORDER BY occupation_category
                """,
                (source,),
            )
        ]
        policy_row = connection.execute(
            """
            SELECT license_status, collection_allowed, llm_processing_allowed,
                   display_allowed, dataset_type
            FROM data_sources WHERE name=?
            """,
            (source,),
        ).fetchone()
        keyword_sets = _raw_keyword_sets(connection, source)

    multi_keyword_ids = {
        job_id for job_id, keywords in keyword_sets.items() if len(keywords) > 1
    }
    records: list[dict[str, Any]] = []
    flag_counts: Counter[str] = Counter()
    contact_counts: Counter[str] = Counter()
    exact_groups: dict[str, list[int]] = defaultdict(list)

    for row in rows:
        cleaned = clean_jd_text(row["job_description"])
        flags = set(cleaned.quality_flags)
        category = str(row["occupation_category"] or "")
        occupation_flag = _occupation_flag(category, str(row["job_title"] or ""))
        if occupation_flag:
            flags.add(occupation_flag)
        if str(row["job_id"]) in multi_keyword_ids:
            flags.add("collected_by_multiple_keywords")
        record = {
            "source": str(row["source"]),
            "job_id": str(row["job_id"]),
            "occupation_category": category or None,
            "job_title": row["job_title"],
            "company_name": row["company_name"],
            "city": row["city"],
            "cleaned_jd": cleaned.cleaned_jd,
            "original_length": cleaned.original_length,
            "cleaned_length": cleaned.cleaned_length,
            "cleaning_status": cleaned.cleaning_status,
            "quality_flags": sorted(flags),
            "cleaning_version": CLEANING_VERSION,
            "cleaning_metrics": cleaned.metrics,
        }
        records.append(record)
        if cleaned.cleaned_jd:
            exact_groups[cleaned.cleaned_jd].append(len(records) - 1)

    duplicate_groups = [indexes for indexes in exact_groups.values() if len(indexes) > 1]
    duplicate_indexes = {index for group in duplicate_groups for index in group}
    for index, record in enumerate(records):
        flags = set(record["quality_flags"])
        if index in duplicate_indexes:
            flags.add("exact_duplicate_across_jobs")
        record["quality_flags"] = sorted(flags)
        record["cleaning_status"] = (
            "needs_review" if flags & REVIEW_FLAGS else "clean"
        )
        flag_counts.update(flags)
        contact_counts.update(record["cleaning_metrics"]["contact_redactions"])

    jsonl = "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        for record in records
    )
    _atomic_text(cleaned_path, jsonl)

    with contextlib.closing(_read_only_connection(database)) as connection:
        after_jobs = _snapshot(connection, "jobs")
        after_raw = _snapshot(connection, "raw_jobs")

    original_lengths = [int(record["original_length"]) for record in records]
    cleaned_lengths = [int(record["cleaned_length"]) for record in records]
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "source": source,
        "database": str(database),
        "cleaning_version": CLEANING_VERSION,
        "input": {
            "jobs_total": total,
            "full_jd": len(rows),
            "list_only": total - len(rows),
            "occupation_distribution": distribution,
        },
        "output": {
            "records": len(records),
            "clean": sum(record["cleaning_status"] == "clean" for record in records),
            "needs_review": sum(
                record["cleaning_status"] == "needs_review" for record in records
            ),
            "cleaned_jds": str(cleaned_path),
        },
        "quality": {
            "original_length": _length_statistics(original_lengths),
            "cleaned_length": _length_statistics(cleaned_lengths),
            "original_characters": sum(original_lengths),
            "cleaned_characters": sum(cleaned_lengths),
            "empty_jd": flag_counts["empty_jd"],
            "suspected_truncation": flag_counts["suspected_truncation"],
            "abnormal_characters": flag_counts["abnormal_characters"],
            "flag_counts": dict(sorted(flag_counts.items())),
        },
        "noise": {
            "html_records": flag_counts["html_removed"],
            "script_style_records": flag_counts["script_or_style_block_removed"]
            + flag_counts["plain_script_or_css_noise"],
            "page_noise_records": flag_counts["page_noise_removed"],
            "noise_lines_removed": sum(
                int(record["cleaning_metrics"]["noise_lines_removed"])
                for record in records
            ),
        },
        "contacts": {
            **{key: int(contact_counts[key]) for key in (
                "mobile_phone", "landline_phone", "email", "wechat", "qq"
            )},
            "ambiguous_records": flag_counts["ambiguous_contact_requires_review"],
        },
        "duplicates": {
            "internal_repetition_records": flag_counts["internal_repetition_removed"],
            "internal_repeated_blocks_removed": sum(
                int(record["cleaning_metrics"]["repeated_paragraphs_removed"])
                for record in records
            ),
            "exact_duplicate_groups": len(duplicate_groups),
            "exact_duplicate_records": len(duplicate_indexes),
            "multi_keyword_jobs": len(multi_keyword_ids),
        },
        "classification": {
            "anomaly_records": flag_counts["occupation_category_anomaly"],
            "unknown_category_records": flag_counts["unknown_occupation_category"],
        },
        "source_policy": dict(policy_row) if policy_row is not None else None,
        "data_protection": {
            "jobs_rows_unchanged": before_jobs == after_jobs,
            "raw_rows_unchanged": before_raw == after_raw,
            "job_description_overwritten": False,
            "raw_payload_overwritten": False,
        },
        "deepseek_calls": 0,
    }
    _atomic_text(
        json_report_path,
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    )
    _atomic_text(markdown_report_path, _markdown(report, cleaned_path))
    return report


__all__ = ["OCCUPATION_HINTS", "run_jd_quality_pipeline"]
