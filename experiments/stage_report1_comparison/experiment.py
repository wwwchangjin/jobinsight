from __future__ import annotations

import json
import random
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from jobinsight.education import normalize_education


EXPERIMENT_SEED = 20261113
EXPERIMENT_SOURCE = "boss_zhipin"
F2_PROMPT_VERSION = "stage_f2_real_v2"
F3_NORMALIZATION_VERSION = "stage_f3_rules_v1"
EXPERIMENT_OCCUPATIONS = (
    "人力资源",
    "制造工程",
    "市场营销",
    "教育",
    "物流供应链",
    "设计新媒体",
    "软件开发",
    "金融财会",
)
EXPERIENCE_CATEGORIES = (
    "经验不限",
    "应届生",
    "在校/实习",
    "1年以内",
    "1-3年",
    "3-5年",
    "5-10年",
    "10年以上",
    "未标注",
)


class ExperimentInputError(ValueError):
    """Raised when the fixed comparison scope cannot be constructed safely."""


@dataclass(frozen=True, slots=True)
class ExperimentSample:
    sample_order: int
    source: str
    job_id: str
    occupation_category: str
    cleaned_jd: str
    jd_length: int
    original_length: int
    cleaning_version: str
    database_original_jd_length: int
    extraction_id: int


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _write_json(path: Path, value: Any) -> None:
    _atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    _atomic_write(
        path,
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
    )


def _read_cleaned_jds(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        raise ExperimentInputError(f"F1 cleaned JD file does not exist: {path}")
    rows: dict[str, dict[str, Any]] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ExperimentInputError(
                f"Invalid F1 JSONL at line {line_number}."
            ) from exc
        if not isinstance(row, dict):
            raise ExperimentInputError(f"F1 JSONL line {line_number} is not an object.")
        source = str(row.get("source") or "").strip()
        job_id = str(row.get("job_id") or "").strip()
        cleaned_jd = str(row.get("cleaned_jd") or "").strip()
        if source != EXPERIMENT_SOURCE or row.get("cleaning_status") != "clean":
            continue
        if not job_id or not cleaned_jd:
            raise ExperimentInputError(
                f"Clean F1 record at line {line_number} has no job_id or cleaned_jd."
            )
        if job_id in rows:
            raise ExperimentInputError(f"Duplicate clean F1 job_id: {job_id}")
        rows[job_id] = row
    if not rows:
        raise ExperimentInputError("No eligible F1 cleaned JD records were found.")
    return rows


def _connect_read_only(database: Path) -> sqlite3.Connection:
    if not database.is_file():
        raise ExperimentInputError(f"Database does not exist: {database}")
    connection = sqlite3.connect(
        f"file:{database.resolve().as_posix()}?mode=ro", uri=True
    )
    connection.row_factory = sqlite3.Row
    return connection


def _load_database_scope(database: Path) -> tuple[dict[str, sqlite3.Row], dict[str, list[sqlite3.Row]]]:
    with _connect_read_only(database) as connection:
        rows = connection.execute(
            """
            SELECT j.id AS job_db_id, j.source, j.job_id, j.occupation_category,
                   j.detail_status, LENGTH(COALESCE(j.job_description,'')) AS original_jd_length,
                   c.cleaned_jd AS database_cleaned_jd,
                   c.cleaning_version AS database_cleaning_version,
                   c.cleaning_status AS database_cleaning_status,
                   e.id AS extraction_id, e.model_requested, e.model_response,
                   e.prompt_version, e.status AS extraction_status, e.input_quality,
                   e.education, e.experience_years_min,
                   e.professional_skills_json, e.soft_skills_json,
                   e.prompt_tokens, e.completion_tokens, e.total_tokens,
                   e.started_at, e.finished_at
            FROM jobs AS j
            LEFT JOIN cleaned_job_descriptions AS c ON c.id = (
                SELECT c2.id FROM cleaned_job_descriptions AS c2
                WHERE c2.source=j.source AND c2.job_id=j.job_id
                ORDER BY c2.updated_at DESC, c2.id DESC LIMIT 1
            )
            LEFT JOIN job_extractions AS e ON e.id = (
                SELECT e2.id FROM job_extractions AS e2
                WHERE e2.source=j.source AND e2.job_id=j.job_id
                  AND e2.prompt_version=?
                ORDER BY e2.updated_at DESC, e2.id DESC LIMIT 1
            )
            WHERE j.source=? AND j.detail_status='full_jd'
              AND LENGTH(TRIM(COALESCE(j.job_description,'')))>0
            ORDER BY j.occupation_category,j.job_id
            """,
            (F2_PROMPT_VERSION, EXPERIMENT_SOURCE),
        ).fetchall()
        skills = connection.execute(
            """
            SELECT job_id, normalized_skill, skill_type, skill_category, quality_status
            FROM normalized_skills
            WHERE source=? AND prompt_version=? AND normalization_version=?
              AND quality_status!='filtered'
            ORDER BY job_id, skill_type, normalized_skill COLLATE NOCASE
            """,
            (EXPERIMENT_SOURCE, F2_PROMPT_VERSION, F3_NORMALIZATION_VERSION),
        ).fetchall()
    by_job = {str(row["job_id"]): row for row in rows}
    skills_by_job: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in skills:
        skills_by_job[str(row["job_id"])].append(row)
    return by_job, skills_by_job


def _select_samples(
    cleaned: dict[str, dict[str, Any]],
    database_rows: dict[str, sqlite3.Row],
    *,
    seed: int,
    per_occupation: int = 3,
) -> list[ExperimentSample]:
    eligible: dict[str, list[str]] = defaultdict(list)
    for job_id, payload in cleaned.items():
        row = database_rows.get(job_id)
        if row is None:
            continue
        category = str(payload.get("occupation_category") or "").strip()
        if category != str(row["occupation_category"] or "").strip():
            raise ExperimentInputError(f"Occupation mismatch for {job_id}.")
        if str(row["database_cleaning_status"] or "") != "clean":
            raise ExperimentInputError(f"Database cleaning status is not clean for {job_id}.")
        if str(row["database_cleaned_jd"] or "") != str(payload["cleaned_jd"]).strip():
            raise ExperimentInputError(
                f"F1 JSONL and database cleaned_jd differ for {job_id}; comparison blocked."
            )
        if str(row["extraction_status"] or "") != "success":
            continue
        eligible[category].append(job_id)

    shortages = {
        category: len(eligible.get(category, []))
        for category in EXPERIMENT_OCCUPATIONS
        if len(eligible.get(category, [])) < per_occupation
    }
    if shortages:
        raise ExperimentInputError(
            f"At least {per_occupation} records are required per occupation; available={shortages}."
        )

    rng = random.Random(seed)
    samples: list[ExperimentSample] = []
    order = 1
    for category in EXPERIMENT_OCCUPATIONS:
        selected = sorted(rng.sample(sorted(eligible[category]), per_occupation))
        for job_id in selected:
            payload = cleaned[job_id]
            row = database_rows[job_id]
            cleaned_jd = str(payload["cleaned_jd"]).strip()
            samples.append(
                ExperimentSample(
                    sample_order=order,
                    source=EXPERIMENT_SOURCE,
                    job_id=job_id,
                    occupation_category=category,
                    cleaned_jd=cleaned_jd,
                    jd_length=len(cleaned_jd),
                    original_length=int(payload.get("original_length") or len(cleaned_jd)),
                    cleaning_version=str(payload.get("cleaning_version") or "unknown"),
                    database_original_jd_length=int(row["original_jd_length"] or 0),
                    extraction_id=int(row["extraction_id"]),
                )
            )
            order += 1
    return samples


def _canonical(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


def _contains_skill(text: str, candidate: str) -> bool:
    normalized_text = unicodedata.normalize("NFKC", text)
    normalized_candidate = unicodedata.normalize("NFKC", candidate).strip()
    if not normalized_candidate:
        return False
    if re.search(r"[A-Za-z0-9]", normalized_candidate):
        pattern = (
            r"(?<![A-Za-z0-9_+#.])"
            + re.escape(normalized_candidate)
            + r"(?![A-Za-z0-9_+#.])"
        )
        return re.search(pattern, normalized_text, flags=re.IGNORECASE) is not None
    return normalized_candidate.casefold() in normalized_text.casefold()


def _experience_bucket(years: int | None) -> str:
    if years is None:
        return "未标注"
    if years < 1:
        return "1年以内"
    if years < 3:
        return "1-3年"
    if years < 5:
        return "3-5年"
    if years < 10:
        return "5-10年"
    return "10年以上"


class TraditionalExtractor:
    """Deterministic baseline using only JD text, regexes and the F3 vocabulary."""

    _EDUCATION_MARKER = re.compile(
        r"学历|大专|专科|高职|本科|学士|硕士|博士|研究生|985|211|双一流|"
        r"education|degree|bachelor|master|doctoral|doctorate|ph\.?\s*d\. ?",
        flags=re.IGNORECASE,
    )
    _UNLIMITED_EXPERIENCE = re.compile(
        r"经验\s*(?:不|无)限|不限\s*经验|无\s*(?:工作)?经验\s*要求|"
        r"学历\s*(?:/|、|和|或)\s*经验\s*(?:不|无)限",
        flags=re.IGNORECASE,
    )
    _INTERN = re.compile(r"在校生|在读|实习生|实习岗位|(?:可|接受)实习")
    _FRESH = re.compile(r"应届(?:生|毕业生)?|应届可|接受应届|毕业\s*1\s*年内")
    _RANGE_YEARS = re.compile(r"(?<!\d)(\d{1,2})\s*[-~—–至到]\s*(\d{1,2})\s*年")
    _AT_MOST_YEARS = re.compile(r"(?<!\d)(\d{1,2})\s*年\s*(?:以内|以下)")
    _MIN_YEARS = re.compile(
        r"(?:至少|最低|不少于|具有|具备|要求)?\s*(\d{1,2})\s*年\s*"
        r"(?:以上|及以上|工作经验|经验)"
    )

    def __init__(self, skill_config_path: str | Path) -> None:
        payload = json.loads(Path(skill_config_path).read_text(encoding="utf-8"))
        self.normalization_version = str(payload["normalization_version"])
        category_by_canonical: dict[str, tuple[str, str]] = {}
        display_by_key: dict[str, str] = {}
        for category, skills in payload["category_skills"].items():
            skill_type = "soft" if category == "软技能" else "professional"
            for skill in skills:
                key = _canonical(str(skill))
                category_by_canonical[key] = (skill_type, str(category))
                display_by_key[key] = str(skill)

        candidates: dict[str, set[str]] = defaultdict(set)
        for key, display in display_by_key.items():
            candidates[key].add(display)
        for alias, normalized in payload["aliases"].items():
            normalized_key = _canonical(str(normalized))
            if normalized_key in category_by_canonical:
                candidates[normalized_key].add(str(alias))

        self._skill_entries: list[tuple[str, str, str, tuple[str, ...]]] = []
        for key, variants in candidates.items():
            skill_type, category = category_by_canonical[key]
            self._skill_entries.append(
                (
                    display_by_key[key],
                    skill_type,
                    category,
                    tuple(sorted(variants, key=lambda value: (-len(value), value.casefold()))),
                )
            )
        self._skill_entries.sort(key=lambda item: item[0].casefold())

    def extract_education(self, jd: str) -> str:
        fragments = [
            value.strip()
            for value in re.split(r"[\n。；;]", unicodedata.normalize("NFKC", jd))
            if self._EDUCATION_MARKER.search(value)
        ]
        if not fragments:
            return "未标注"
        return normalize_education("；".join(fragments)).education_normalized

    def extract_experience(self, jd: str) -> str:
        text = unicodedata.normalize("NFKC", jd)
        if self._UNLIMITED_EXPERIENCE.search(text):
            return "经验不限"
        if self._INTERN.search(text):
            return "在校/实习"
        if self._FRESH.search(text):
            return "应届生"
        ranges = [(int(a), int(b)) for a, b in self._RANGE_YEARS.findall(text)]
        if ranges:
            minimum = min(min(a, b) for a, b in ranges)
            return _experience_bucket(minimum)
        at_most = [int(value) for value in self._AT_MOST_YEARS.findall(text)]
        if at_most:
            return "1年以内" if min(at_most) <= 1 else _experience_bucket(min(at_most))
        minimums = [int(value) for value in self._MIN_YEARS.findall(text)]
        if minimums:
            return _experience_bucket(min(minimums))
        return "未标注"

    def extract_skills(self, jd: str) -> tuple[list[str], list[str]]:
        professional: set[str] = set()
        soft: set[str] = set()
        for normalized, skill_type, _category, variants in self._skill_entries:
            if any(_contains_skill(jd, variant) for variant in variants):
                (soft if skill_type == "soft" else professional).add(normalized)
        return (
            sorted(professional, key=str.casefold),
            sorted(soft, key=str.casefold),
        )

    def extract(self, sample: ExperimentSample) -> dict[str, Any]:
        started = time.perf_counter_ns()
        education = self.extract_education(sample.cleaned_jd)
        experience = self.extract_experience(sample.cleaned_jd)
        professional, soft = self.extract_skills(sample.cleaned_jd)
        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
        return {
            "job_id": sample.job_id,
            "occupation_category": sample.occupation_category,
            "education": education,
            "experience": experience,
            "professional_skills": professional,
            "soft_skills": soft,
            "processing_time_ms": round(elapsed_ms, 3),
            "method": "regex_keyword_f3_dictionary",
            "skill_normalization_version": self.normalization_version,
            "input_field": "cleaned_jd",
        }


def _parse_json_list(value: Any) -> list[str]:
    try:
        payload = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [str(item).strip() for item in payload if isinstance(item, str) and item.strip()]


def _elapsed_ms(started_at: Any, finished_at: Any) -> float | None:
    if not started_at or not finished_at:
        return None
    try:
        started = datetime.fromisoformat(str(started_at))
        finished = datetime.fromisoformat(str(finished_at))
    except ValueError:
        return None
    return round(max((finished - started).total_seconds() * 1000, 0.0), 3)


def _adapt_ai_result(
    sample: ExperimentSample,
    row: sqlite3.Row,
    normalized_skill_rows: list[sqlite3.Row],
) -> dict[str, Any]:
    professional = sorted(
        {
            str(item["normalized_skill"])
            for item in normalized_skill_rows
            if str(item["skill_type"]) == "professional"
        },
        key=str.casefold,
    )
    soft = sorted(
        {
            str(item["normalized_skill"])
            for item in normalized_skill_rows
            if str(item["skill_type"]) == "soft"
        },
        key=str.casefold,
    )
    years = row["experience_years_min"]
    return {
        "job_id": sample.job_id,
        "occupation_category": sample.occupation_category,
        "education": normalize_education(row["education"]).education_normalized,
        "experience": _experience_bucket(None if years is None else int(years)),
        "professional_skills": professional,
        "soft_skills": soft,
        "processing_time_ms": _elapsed_ms(row["started_at"], row["finished_at"]),
        "method": "deepseek_f2_v2_with_f3_normalization",
        "model_requested": str(row["model_requested"]),
        "model_response": str(row["model_response"] or ""),
        "prompt_version": str(row["prompt_version"]),
        "skill_normalization_version": F3_NORMALIZATION_VERSION,
        "status": str(row["extraction_status"]),
        "started_at": str(row["started_at"]),
        "finished_at": str(row["finished_at"] or ""),
        "prompt_tokens": int(row["prompt_tokens"] or 0),
        "completion_tokens": int(row["completion_tokens"] or 0),
        "total_tokens": int(row["total_tokens"] or 0),
        "education_raw": row["education"],
        "experience_years_min": years,
        "professional_skills_raw": _parse_json_list(row["professional_skills_json"]),
        "soft_skills_raw": _parse_json_list(row["soft_skills_json"]),
        "input_field": "cleaned_jd",
        "reused_existing_result": True,
        "supplemented_with_api": False,
    }


def _manifest(
    samples: list[ExperimentSample],
    *,
    database: Path,
    cleaned_jds: Path,
    seed: int,
    database_rows: dict[str, sqlite3.Row],
) -> dict[str, Any]:
    counts = Counter(sample.occupation_category for sample in samples)
    return {
        "experiment": "traditional_vs_deepseek_stage_report_1",
        "phase": "ground_truth_preparation",
        "source": EXPERIMENT_SOURCE,
        "input_text_field": "cleaned_jd",
        "input_file": str(cleaned_jds.as_posix()),
        "database": str(database.as_posix()),
        "random_seed": seed,
        "sampling_method": "stratified_without_replacement",
        "samples_per_occupation": 3,
        "sample_count": len(samples),
        "occupation_counts": dict(counts),
        "same_input_for_both_methods": True,
        "deepseek_calls_in_phase_one": 0,
        "ground_truth_status": "pending_human_review",
        "samples": [
            {
                "sample_order": sample.sample_order,
                "source": sample.source,
                "job_id": sample.job_id,
                "occupation_category": sample.occupation_category,
                "jd_length": sample.jd_length,
                "original_length": sample.original_length,
                "database_original_jd_length": sample.database_original_jd_length,
                "cleaning_version": sample.cleaning_version,
                "f2_extraction_id": sample.extraction_id,
                "f2_status": str(database_rows[sample.job_id]["extraction_status"]),
                "f2_prompt_version": str(database_rows[sample.job_id]["prompt_version"]),
                "f2_model_requested": str(database_rows[sample.job_id]["model_requested"]),
                "f2_model_response": str(database_rows[sample.job_id]["model_response"] or ""),
                "ai_result_reused": True,
            }
            for sample in samples
        ],
    }


def _experiment_design(manifest: dict[str, Any]) -> str:
    rows = [
        "# 传统规则抽取 vs DeepSeek 抽取：实验设计（第一阶段）",
        "",
        "## 1. 实验目的",
        "",
        "在同一批真实招聘 JD 上比较确定性规则基线与 JobInsight DeepSeek F2 v2 抽取方案。第一阶段只完成样本、两种方法输出和人工标注表，不计算准确率、召回率或 F1。",
        "",
        "## 2. 数据与抽样",
        "",
        f"- 数据源：`{manifest['source']}`。",
        f"- 共同输入：`{manifest['input_file']}` 中的 `cleaned_jd`。这是 F2 v2 实际使用的 F1 清洗文本，可确保两种方法输入完全一致。",
        "- 原始 JD 仍保留在业务数据库；实验不读取其内容作为后备，也不改写数据库。",
        f"- 固定随机种子：`{manifest['random_seed']}`。",
        f"- 分层无放回抽样：8 个职业各 3 条，共 {manifest['sample_count']} 条。",
        "- 抽样候选必须同时满足：F1 `clean`、数据库 `full_jd`、非空清洗文本、F2 v2 成功且职业关联一致。",
        "",
        "## 3. 传统方法",
        "",
        "- 学历：从 JD 中筛选学历相关片段，再复用 `stage_g2_1_education_v1` 的确定性标准化规则。",
        "- 经验：使用不限、应届、实习、年限区间和最低年限正则，映射到统一九类。",
        "- 技能：仅使用 `stage_f3_rules_v1` 的标准技能词表和别名，在 JD 中进行边界感知的关键词匹配；同一 JD 内按标准技能名去重。",
        "- 不读取 F2/DeepSeek 的学历、经验或技能作为规则输入，不调用任何模型或外部 API。",
        "",
        "## 4. AI 方法",
        "",
        "- 复用相同 job_id 的既有 `stage_f2_real_v2` 成功记录，本阶段 DeepSeek 调用为 0。",
        "- 学历通过同一学历标准化规则映射；技能使用既有 F3 标准技能名，排除 F3 明确标记为 `filtered` 的条目。",
        "- F2 Schema 只保留最低经验年数，因此经验分类由 `experience_years_min` 确定性映射；无法表达的应届、实习和不限语义会保留为该方法的评估限制。",
        "- DeepSeek 输出仅是待评价结果，不作为人工标准答案。",
        "",
        "## 5. Ground Truth 标注",
        "",
        "人工审核者必须逐条阅读标注表中的 JD，再填写学历、经验、专业技能和软技能。两种方法建议只作辅助；不能直接复制任一方法作为标准答案。无法确认时标记为“不确定”并填写备注。",
        "",
        "技能建议使用中文分号 `；` 分隔，先按 F3 别名统一标准名称；只有 JD 明确要求或明确体现的能力才进入标准答案。",
        "",
        "## 6. 后续评价（等待人工确认）",
        "",
        "- 学历、经验：Accuracy、宏平均 Precision、Recall、F1。",
        "- 专业技能、软技能及合并技能：集合 Precision、Recall、F1 和逐 JD 完全匹配率。",
        "- 效率：规则与历史 DeepSeek 记录的平均/总处理时间、Token。",
        "- 在 `review_status` 全部完成前，不生成正式指标、错误案例结论或 PPT 对比图。",
        "",
        "## 7. 样本清单",
        "",
        "| 序号 | 职业 | job_id | 实验 JD 长度 |",
        "|---:|---|---|---:|",
    ]
    for sample in manifest["samples"]:
        rows.append(
            f"| {sample['sample_order']} | {sample['occupation_category']} | `{sample['job_id']}` | {sample['jd_length']} |"
        )
    rows.extend(["", "当前状态：等待人工 Ground Truth 复核。", ""])
    return "\n".join(rows)


def _run_script_text() -> str:
    return r'''param(
    [string]$Database = "data\stage_e2_import_test.db",
    [string]$InputFile = "data\processed\boss\202611\cleaned_jds.jsonl",
    [string]$OutputDirectory = "reports\stage_report1_comparison",
    [int]$Seed = 20261113,
    [switch]$SkipWorkbook
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Push-Location $projectRoot
try {
    & .\.venv\Scripts\python.exe scripts\run_stage_report1_comparison.py `
        --database $Database `
        --input $InputFile `
        --output $OutputDirectory `
        --seed $Seed

    if (-not $SkipWorkbook) {
        $dependencyRoot = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\node"
        $nodeModules = Join-Path $dependencyRoot "node_modules"
        $nodeExe = Join-Path $dependencyRoot "bin\node.exe"
        if (-not (Test-Path -LiteralPath $nodeModules -PathType Container)) {
            throw "Artifact Tool runtime not found. Re-run with -SkipWorkbook or configure the runtime."
        }
        if (-not (Test-Path -LiteralPath $nodeExe -PathType Leaf)) {
            $nodeExe = (Get-Command node -ErrorAction Stop).Source
        }
        $temporary = Join-Path ([IO.Path]::GetTempPath()) ("jobinsight_stage_report1_" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Path $temporary | Out-Null
        New-Item -ItemType Junction -Path (Join-Path $temporary "node_modules") -Target $nodeModules | Out-Null
        Copy-Item -LiteralPath experiments\stage_report1_comparison\build_annotation_workbook.mjs -Destination (Join-Path $temporary "build_annotation_workbook.mjs")
        & $nodeExe (Join-Path $temporary "build_annotation_workbook.mjs") `
            (Resolve-Path $OutputDirectory).Path `
            (Resolve-Path $InputFile).Path
    }
}
finally {
    Pop-Location
}
'''


def prepare_phase_one(
    *,
    database_path: str | Path,
    cleaned_jds_path: str | Path,
    skill_config_path: str | Path,
    output_directory: str | Path,
    seed: int = EXPERIMENT_SEED,
) -> dict[str, Any]:
    database = Path(database_path).resolve()
    cleaned_path = Path(cleaned_jds_path).resolve()
    output = Path(output_directory).resolve()
    cleaned = _read_cleaned_jds(cleaned_path)
    database_rows, skills_by_job = _load_database_scope(database)
    samples = _select_samples(cleaned, database_rows, seed=seed)
    extractor = TraditionalExtractor(skill_config_path)
    traditional = [extractor.extract(sample) for sample in samples]
    ai = [
        _adapt_ai_result(sample, database_rows[sample.job_id], skills_by_job[sample.job_id])
        for sample in samples
    ]
    manifest = _manifest(
        samples,
        database=database,
        cleaned_jds=cleaned_path,
        seed=seed,
        database_rows=database_rows,
    )
    ids = [sample.job_id for sample in samples]
    if ids != [row["job_id"] for row in traditional] or ids != [row["job_id"] for row in ai]:
        raise ExperimentInputError("Traditional and AI outputs do not have the same ordered sample IDs.")

    output.mkdir(parents=True, exist_ok=True)
    _write_json(output / "sample_manifest.json", manifest)
    _write_jsonl(output / "traditional_results.jsonl", traditional)
    _write_jsonl(output / "ai_results.jsonl", ai)
    _atomic_write(output / "experiment_design.md", _experiment_design(manifest))
    _atomic_write(output / "run_experiment.ps1", _run_script_text())
    status = {
        "phase": "ground_truth_preparation",
        "sample_count": len(samples),
        "traditional_success": len(traditional),
        "ai_results_reused": len(ai),
        "ai_results_supplemented": 0,
        "deepseek_calls": 0,
        "ground_truth_status": "pending_human_review",
        "formal_metrics_generated": False,
        "outputs": {
            "sample_manifest": str((output / "sample_manifest.json").resolve()),
            "traditional_results": str((output / "traditional_results.jsonl").resolve()),
            "ai_results": str((output / "ai_results.jsonl").resolve()),
            "annotation_workbook": str((output / "ground_truth_annotation.xlsx").resolve()),
        },
    }
    _write_json(output / "phase1_status.json", status)
    return status


__all__ = [
    "EXPERIENCE_CATEGORIES",
    "EXPERIMENT_OCCUPATIONS",
    "EXPERIMENT_SEED",
    "ExperimentInputError",
    "ExperimentSample",
    "TraditionalExtractor",
    "prepare_phase_one",
]

