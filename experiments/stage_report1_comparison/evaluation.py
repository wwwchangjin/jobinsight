from __future__ import annotations

import csv
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from jobinsight.education import EDUCATION_CATEGORIES, normalize_education

from .experiment import EXPERIENCE_CATEGORIES


METHODS = ("traditional", "deepseek")
SKILL_GROUPS = ("professional", "soft", "combined")


class EvaluationInputError(ValueError):
    """Raised before scoring when the frozen experiment inputs do not reconcile."""


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _write_json(path: Path, payload: Any) -> None:
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvaluationInputError(f"Invalid JSONL line {line_number}: {path}") from exc
        if not isinstance(row, dict):
            raise EvaluationInputError(f"JSONL line {line_number} is not an object: {path}")
        rows.append(row)
    return rows


def _index_unique(rows: Iterable[dict[str, Any]], *, label: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        job_id = str(row.get("job_id") or "").strip()
        if not job_id:
            raise EvaluationInputError(f"{label} contains an empty job_id.")
        if job_id in indexed:
            raise EvaluationInputError(f"{label} contains duplicate job_id={job_id}.")
        indexed[job_id] = row
    return indexed


def _canonical_key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


@dataclass(frozen=True, slots=True)
class NormalizedSkill:
    value: str
    known_to_f3: bool


class F3SkillCanonicalizer:
    """Exact F3 alias normalization that retains unknown human labels verbatim."""

    def __init__(self, config_path: str | Path) -> None:
        payload = json.loads(Path(config_path).read_text(encoding="utf-8"))
        self.version = str(payload["normalization_version"])
        self._canonical: dict[str, str] = {}
        for skills in payload["category_skills"].values():
            for value in skills:
                self._canonical[_canonical_key(str(value))] = str(value)
        for normalized in payload["aliases"].values():
            self._canonical.setdefault(_canonical_key(str(normalized)), str(normalized))
        self._aliases = {
            _canonical_key(str(alias)): str(normalized)
            for alias, normalized in payload["aliases"].items()
        }

    def normalize(self, value: str) -> NormalizedSkill:
        text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value)).strip())
        key = _canonical_key(text)
        if key in self._aliases:
            normalized = self._aliases[key]
            return NormalizedSkill(normalized, True)
        if key in self._canonical:
            return NormalizedSkill(self._canonical[key], True)
        return NormalizedSkill(text, False)


EMPTY_SKILL_MARKERS = {"", "无", "空", "none", "null", "[]", "未标注", "不适用"}


def _split_skill_cell(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        items = [str(item) for item in value]
    else:
        text = str(value).strip()
        if _canonical_key(text) in EMPTY_SKILL_MARKERS:
            return []
        items = re.split(r"[；;\r\n]+", text)
    return [item.strip() for item in items if _canonical_key(item) not in EMPTY_SKILL_MARKERS]


def normalize_skill_set(
    value: Any,
    canonicalizer: F3SkillCanonicalizer,
) -> tuple[set[str], set[str]]:
    normalized: dict[str, str] = {}
    unknown: dict[str, str] = {}
    for item in _split_skill_cell(value):
        result = canonicalizer.normalize(item)
        key = _canonical_key(result.value)
        normalized[key] = result.value
        if not result.known_to_f3:
            unknown[key] = result.value
    return set(normalized.values()), set(unknown.values())


def normalize_education_label(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    if text in EDUCATION_CATEGORIES:
        return text
    return normalize_education(text or None).education_normalized


def _year_bucket(years: int) -> str:
    if years < 1:
        return "1年以内"
    if years < 3:
        return "1-3年"
    if years < 5:
        return "3-5年"
    if years < 10:
        return "5-10年"
    return "10年以上"


def normalize_experience_label(value: Any) -> str:
    text = "" if value is None else unicodedata.normalize("NFKC", str(value)).strip()
    compact = re.sub(r"\s+", "", text)
    if compact in EXPERIENCE_CATEGORIES:
        return compact
    if not compact or compact in {"null", "none"}:
        return "未标注"
    if re.search(r"经验(?:不|无)限|不限经验|无(?:工作)?经验要求", compact):
        return "经验不限"
    if re.search(r"应届", compact):
        return "应届生"
    if re.search(r"在校|实习", compact):
        return "在校/实习"
    match = re.search(r"(?<!\d)(\d{1,2})[-~—–至到](\d{1,2})年", compact)
    if match:
        return _year_bucket(min(int(match.group(1)), int(match.group(2))))
    match = re.search(r"(?<!\d)(\d{1,2})年(?:以上|及以上|工作经验|经验)?", compact)
    if match:
        return _year_bucket(int(match.group(1)))
    raise EvaluationInputError(f"Unrecognized experience label: {text!r}")


def _load_ground_truth(export_path: Path) -> list[dict[str, Any]]:
    payload = json.loads(export_path.read_text(encoding="utf-8"))
    values = payload.get("values")
    if not isinstance(values, list):
        raise EvaluationInputError("Ground Truth workbook export has no values matrix.")
    header_index = None
    for index, row in enumerate(values):
        if isinstance(row, list) and "job_id" in row and "review_status" in row:
            header_index = index
            break
    if header_index is None:
        raise EvaluationInputError("Ground Truth workbook header was not found.")
    headers = [str(value or "").strip() for value in values[header_index]]
    required = {
        "job_id",
        "职业类别",
        "JD 原文（cleaned_jd）",
        "人工确认学历",
        "人工确认经验",
        "人工确认专业技能",
        "人工确认软技能",
        "review_status",
    }
    missing = sorted(required - set(headers))
    if missing:
        raise EvaluationInputError(f"Ground Truth workbook is missing columns: {missing}")
    rows: list[dict[str, Any]] = []
    for raw in values[header_index + 1 :]:
        row = list(raw) + [None] * max(0, len(headers) - len(raw))
        record = dict(zip(headers, row, strict=False))
        if str(record.get("job_id") or "").strip():
            rows.append(record)
    return rows


def _load_cleaned_input(path: Path) -> dict[str, str]:
    rows = _read_jsonl(path)
    return {
        str(row["job_id"]): str(row["cleaned_jd"]).strip()
        for row in rows
        if row.get("source") == "boss_zhipin" and row.get("cleaning_status") == "clean"
    }


def _round(value: float) -> float:
    return round(float(value), 6)


def _safe_div(numerator: int | float, denominator: int | float) -> float:
    return 0.0 if denominator == 0 else float(numerator) / float(denominator)


def multiclass_metrics(
    truth: list[str],
    predictions: list[str],
    labels: Iterable[str],
) -> dict[str, Any]:
    label_list = list(labels)
    if len(truth) != len(predictions) or not truth:
        raise ValueError("Multiclass inputs must be nonempty and aligned.")
    unknown = (set(truth) | set(predictions)) - set(label_list)
    if unknown:
        raise ValueError(f"Labels outside the configured classes: {sorted(unknown)}")
    matrix = [[0 for _ in label_list] for _ in label_list]
    index = {label: position for position, label in enumerate(label_list)}
    for actual, predicted in zip(truth, predictions, strict=True):
        matrix[index[actual]][index[predicted]] += 1

    per_category: dict[str, dict[str, Any]] = {}
    active: list[str] = []
    for position, label in enumerate(label_list):
        tp = matrix[position][position]
        support = sum(matrix[position])
        predicted_count = sum(row[position] for row in matrix)
        fp = predicted_count - tp
        fn = support - tp
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * precision * recall, precision + recall)
        if support > 0 or predicted_count > 0:
            active.append(label)
        per_category[label] = {
            "support": support,
            "predicted_count": predicted_count,
            "correct_count": tp,
            "precision": _round(precision),
            "recall": _round(recall),
            "f1": _round(f1),
        }
    macro_precision = sum(per_category[label]["precision"] for label in active) / len(active)
    macro_recall = sum(per_category[label]["recall"] for label in active) / len(active)
    macro_f1 = sum(per_category[label]["f1"] for label in active) / len(active)
    total = len(truth)
    weighted_f1 = sum(
        per_category[label]["f1"] * per_category[label]["support"]
        for label in label_list
    ) / total
    return {
        "sample_count": total,
        "accuracy": _round(sum(a == p for a, p in zip(truth, predictions, strict=True)) / total),
        "macro_precision": _round(macro_precision),
        "macro_recall": _round(macro_recall),
        "macro_f1": _round(macro_f1),
        "weighted_f1": _round(weighted_f1),
        "macro_labels": active,
        "per_category": per_category,
        "confusion_matrix": {
            "labels": label_list,
            "rows_are_actual": True,
            "columns_are_predicted": True,
            "matrix": matrix,
            "total": sum(sum(row) for row in matrix),
        },
    }


def _set_score(predicted: set[str], actual: set[str]) -> dict[str, float | int | bool]:
    tp = len(predicted & actual)
    fp = len(predicted - actual)
    fn = len(actual - predicted)
    if not predicted and not actual:
        precision = recall = f1 = 1.0
    else:
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * precision * recall, precision + recall)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": _round(precision),
        "recall": _round(recall),
        "f1": _round(f1),
        "exact_match": predicted == actual,
    }


def multilabel_metrics(
    actual_sets: list[set[str]],
    predicted_sets: list[set[str]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if len(actual_sets) != len(predicted_sets) or not actual_sets:
        raise ValueError("Multilabel inputs must be nonempty and aligned.")
    per_record = [
        _set_score(predicted, actual)
        for actual, predicted in zip(actual_sets, predicted_sets, strict=True)
    ]
    tp = sum(int(row["tp"]) for row in per_record)
    fp = sum(int(row["fp"]) for row in per_record)
    fn = sum(int(row["fn"]) for row in per_record)
    if tp == fp == fn == 0:
        micro_precision = micro_recall = micro_f1 = 1.0
    else:
        micro_precision = _safe_div(tp, tp + fp)
        micro_recall = _safe_div(tp, tp + fn)
        micro_f1 = _safe_div(2 * micro_precision * micro_recall, micro_precision + micro_recall)
    count = len(per_record)
    metrics = {
        "sample_count": count,
        "micro": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": _round(micro_precision),
            "recall": _round(micro_recall),
            "f1": _round(micro_f1),
        },
        "macro": {
            "precision": _round(sum(float(row["precision"]) for row in per_record) / count),
            "recall": _round(sum(float(row["recall"]) for row in per_record) / count),
            "f1": _round(sum(float(row["f1"]) for row in per_record) / count),
        },
        "exact_match_rate": _round(sum(bool(row["exact_match"]) for row in per_record) / count),
        "empty_set_convention": (
            "Per-record precision, recall and F1 are 1 when both predicted and Ground Truth "
            "sets are empty; they are 0 when only one side is empty."
        ),
    }
    return metrics, per_record


def _write_confusion_files(output: Path, field: str, method: str, payload: dict[str, Any]) -> None:
    directory = output / "confusion_matrices"
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{field}_{method}"
    _write_json(directory / f"{stem}.json", payload)
    csv_path = directory / f"{stem}.csv"
    temporary = csv_path.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        labels = payload["labels"]
        writer.writerow(["actual\\predicted", *labels])
        for label, row in zip(labels, payload["matrix"], strict=True):
            writer.writerow([label, *row])
    temporary.replace(csv_path)


def _format_percent(value: float) -> str:
    return f"{value * 100:.2f}%"


def _compact_skills(values: set[str]) -> str:
    return "；".join(sorted(values, key=str.casefold)) if values else "无"


def _excerpt(jd: str, anchors: Iterable[str], width: int = 220) -> str:
    text = re.sub(r"\s+", " ", jd).strip()
    location = -1
    for anchor in anchors:
        candidate = str(anchor).strip()
        if candidate:
            location = text.casefold().find(candidate.casefold())
            if location >= 0:
                break
    if location < 0:
        return text[:width] + ("…" if len(text) > width else "")
    start = max(0, location - width // 3)
    end = min(len(text), start + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def _field_exact(record: dict[str, Any], method: str, field: str) -> bool:
    return bool(record["scores"][method][field]["exact_match"])


def _select_error_cases(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[tuple[str, dict[str, Any], str]] = []
    used: set[str] = set()
    fields = ("education", "experience", "professional", "soft")

    # Select explicit focal fields rather than treating an entire multi-field record as binary success/failure.
    ai_better: list[tuple[float, dict[str, Any], str]] = []
    traditional_better: list[tuple[float, dict[str, Any], str]] = []
    both_success: list[tuple[float, dict[str, Any], str]] = []
    both_error: list[tuple[float, dict[str, Any], str]] = []
    for row in records:
        for field in fields:
            t_exact = _field_exact(row, "traditional", field)
            a_exact = _field_exact(row, "deepseek", field)
            if a_exact and not t_exact:
                ai_better.append((1.0, row, field))
            if t_exact and not a_exact:
                traditional_better.append((1.0, row, field))
            if t_exact and a_exact:
                both_success.append((1.0, row, field))
            if not t_exact and not a_exact:
                both_error.append((1.0, row, field))
    if not ai_better or not traditional_better or not both_success or not both_error:
        raise EvaluationInputError("The frozen sample does not contain all four required case types.")

    def priority(item: tuple[float, dict[str, Any], str], case_type: str) -> tuple[float, ...]:
        _base, row, field = item
        t = row["scores"]["traditional"][field]
        a = row["scores"]["deepseek"][field]
        if case_type == "traditional_failed_deepseek_succeeded":
            return (float(a["f1"]) - float(t["f1"]), float(a["f1"]), -float(t["f1"]))
        if case_type == "deepseek_failed_traditional_succeeded":
            return (float(t["f1"]) - float(a["f1"]), float(t["f1"]), -float(a["f1"]))
        if case_type == "both_succeeded":
            common_exact = sum(
                _field_exact(row, "traditional", candidate)
                and _field_exact(row, "deepseek", candidate)
                for candidate in fields
            )
            truth_value = row["ground_truth"].get(field)
            explicit_value = truth_value != "未标注" and truth_value != set()
            return (
                float(bool(explicit_value)),
                float(common_exact),
                float(t["f1"]) + float(a["f1"]),
            )
        return (-(float(t["f1"]) + float(a["f1"])), field in {"professional", "soft"})

    pools = [
        ("traditional_failed_deepseek_succeeded", ai_better),
        ("deepseek_failed_traditional_succeeded", traditional_better),
        ("both_succeeded", both_success),
        ("both_have_errors", both_error),
    ]
    for case_type, pool in pools:
        if case_type == "both_succeeded":
            strong = [
                row
                for row in records
                if row["job_id"] not in used
                and _field_exact(row, "traditional", "education")
                and _field_exact(row, "deepseek", "education")
                and _field_exact(row, "traditional", "experience")
                and _field_exact(row, "deepseek", "experience")
                and row["ground_truth"]["education"] != "未标注"
            ]
            if strong:
                chosen_row = sorted(strong, key=lambda row: row["job_id"])[0]
                selected.append((case_type, chosen_row, "education"))
                used.add(chosen_row["job_id"])
                continue
        available = [item for item in pool if item[1]["job_id"] not in used]
        chosen = max(available or pool, key=lambda item: priority(item, case_type))
        selected.append((case_type, chosen[1], chosen[2]))
        used.add(chosen[1]["job_id"])

    results: list[dict[str, Any]] = []
    for case_type, row, focus in selected:
        truth = row["ground_truth"]
        anchors = list(truth["professional_skills"] | truth["soft_skills"])
        if focus == "experience":
            anchors = [truth["experience"], "经验", "应届", "实习"]
        elif focus == "education":
            anchors = [truth["education"], "学历", "本科", "硕士"]
        if case_type == "traditional_failed_deepseek_succeeded":
            reason = "规则词典或正则未覆盖该表达，DeepSeek 在该重点字段与人工答案一致。"
        elif case_type == "deepseek_failed_traditional_succeeded":
            if focus == "experience":
                reason = "DeepSeek 的 F2 Schema 只持久化明确最低年数，难以表达应届、实习或经验不限；规则命中了明确短语。"
            else:
                reason = "DeepSeek 在该重点字段漏提或颗粒度与人工答案不一致，规则结果与人工答案一致。"
        elif case_type == "both_succeeded":
            reason = "两种方法在该重点字段都与人工答案一致，说明明确、标准化表达适合稳定抽取。"
        else:
            reason = "规则受词典覆盖限制，DeepSeek 又出现漏提、过度抽取或能力颗粒度差异，因此两者均未完全匹配。"
        results.append(
            {
                "case_type": case_type,
                "focus_field": focus,
                "job_id": row["job_id"],
                "occupation_category": row["occupation_category"],
                "jd_excerpt": _excerpt(row["jd"], anchors),
                "ground_truth": row["ground_truth_serializable"],
                "traditional": row["predictions_serializable"]["traditional"],
                "deepseek": row["predictions_serializable"]["deepseek"],
                "reason": reason,
            }
        )
    return results


def _method_name(method: str) -> str:
    return "传统规则" if method == "traditional" else "DeepSeek"


def _winner(left: float, right: float) -> str:
    if math.isclose(left, right, abs_tol=1e-12):
        return "两种方法持平"
    return "传统规则" if left > right else "DeepSeek"


def _error_cases_markdown(cases: list[dict[str, Any]]) -> str:
    type_names = {
        "traditional_failed_deepseek_succeeded": "传统方法失败、DeepSeek 成功",
        "deepseek_failed_traditional_succeeded": "DeepSeek 失败、传统方法成功",
        "both_succeeded": "两种方法都成功",
        "both_have_errors": "两种方法都存在错误",
    }
    field_names = {
        "education": "学历",
        "experience": "经验",
        "professional": "专业技能集合",
        "soft": "软技能集合",
    }
    lines = [
        "# 典型错误案例",
        "",
        "案例类型按标明的重点字段判定；同一岗位的其他字段仍可能存在差异。JD 仅展示必要片段。",
        "",
    ]
    for index, case in enumerate(cases, 1):
        lines.extend([
            f"## {index}. {type_names[case['case_type']]}",
            "",
            f"- job_id：`{case['job_id']}`",
            f"- 职业类别：{case['occupation_category']}",
            f"- 重点字段：{field_names[case['focus_field']]}",
            f"- JD 关键原文：{case['jd_excerpt']}",
            "",
            "| 输出 | 学历 | 经验 | 专业技能 | 软技能 |",
            "|---|---|---|---|---|",
        ])
        for label, key in (("人工标准", "ground_truth"), ("传统规则", "traditional"), ("DeepSeek", "deepseek")):
            row = case[key]
            lines.append(
                f"| {label} | {row['education']} | {row['experience']} | "
                f"{row['professional_skills']} | {row['soft_skills']} |"
            )
        lines.extend(["", f"原因分析：{case['reason']}", ""])
    return "\n".join(lines)


def _comparison_report(metrics: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    t = metrics["methods"]["traditional"]
    a = metrics["methods"]["deepseek"]
    lines = [
        "# 传统规则抽取与 DeepSeek 抽取对比实验报告",
        "",
        "## 1. 实验范围",
        "",
        "本实验使用 24 条真实招聘 JD，覆盖 8 个职业类别，每类 3 条。两种方法使用相同的 F1 `cleaned_jd`。Ground Truth 已完成人工复核。24 条样本属于小规模分层实验，结果不代表整个招聘市场或全部文本风格。",
        "",
        "## 2. 输入核对",
        "",
        "- 样本：24 / 24。",
        "- job_id：全部唯一，传统规则、DeepSeek、人工标注均一一关联。",
        "- 人工复核状态：24 条均为“已复核”。",
        "- JD：人工标注表中的文本与冻结的 F1 实验输入逐字一致。",
        "- DeepSeek：复用历史 `stage_f2_real_v2`，本阶段调用 0 次。",
        "",
        "## 3. 学历与经验",
        "",
        "| 字段 | 方法 | Accuracy | Macro Precision | Macro Recall | Macro F1 | Weighted F1 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for field, label in (("education", "学历"), ("experience", "经验")):
        for method in METHODS:
            row = metrics["methods"][method][field]
            lines.append(
                f"| {label} | {_method_name(method)} | {_format_percent(row['accuracy'])} | "
                f"{_format_percent(row['macro_precision'])} | {_format_percent(row['macro_recall'])} | "
                f"{_format_percent(row['macro_f1'])} | {_format_percent(row['weighted_f1'])} |"
            )
    lines.extend([
        "",
        f"学历 Accuracy：{_winner(t['education']['accuracy'], a['education']['accuracy'])}更高。",
        f"经验 Accuracy：{_winner(t['experience']['accuracy'], a['experience']['accuracy'])}更高。",
        "",
        "Macro 指标对测试集中真实出现或被预测到的类别取平均；完全未出现且从未预测的类别不进入 Macro 平均。混淆矩阵仍固定保留全部标准类别。",
        "",
        "## 4. 技能抽取",
        "",
        "| 技能组 | 方法 | Micro Precision | Micro Recall | Micro F1 | Macro Precision | Macro Recall | Macro F1 | 完全匹配率 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    group_names = {"professional": "专业技能", "soft": "软技能", "combined": "合并技能"}
    for group in SKILL_GROUPS:
        for method in METHODS:
            row = metrics["methods"][method]["skills"][group]
            lines.append(
                f"| {group_names[group]} | {_method_name(method)} | "
                f"{_format_percent(row['micro']['precision'])} | {_format_percent(row['micro']['recall'])} | "
                f"{_format_percent(row['micro']['f1'])} | {_format_percent(row['macro']['precision'])} | "
                f"{_format_percent(row['macro']['recall'])} | {_format_percent(row['macro']['f1'])} | "
                f"{_format_percent(row['exact_match_rate'])} |"
            )
    lines.extend([
        "",
        f"专业技能 Micro F1：{_winner(t['skills']['professional']['micro']['f1'], a['skills']['professional']['micro']['f1'])}更高。",
        f"软技能 Micro F1：{_winner(t['skills']['soft']['micro']['f1'], a['skills']['soft']['micro']['f1'])}更高。",
        "",
        "技能先执行 F3 精确别名映射，并在每条 JD 内按标准名称去重。词典外技能不删除，而是保留原名并记录在指标 JSON 的 `normalization_audit`。`无`表示空集合。逐条 Macro 计算中，两边均为空时 Precision、Recall、F1 记为 1；仅一边为空时均记为 0。",
        "",
        "## 5. 效率",
        "",
        "| 指标 | 传统规则 | DeepSeek |",
        "|---|---:|---:|",
        f"| 平均处理时间 | {metrics['efficiency']['traditional']['average_processing_time_ms']:.3f} ms/条 | {metrics['efficiency']['deepseek']['average_processing_time_ms']:.3f} ms/条 |",
        f"| 总处理时间 | {metrics['efficiency']['traditional']['total_processing_time_ms']:.3f} ms | {metrics['efficiency']['deepseek']['total_processing_time_ms']:.3f} ms |",
        f"| 每条平均 Token | 不适用 | {metrics['efficiency']['deepseek']['average_total_tokens']:.2f} |",
        f"| 总 Token | 不适用 | {metrics['efficiency']['deepseek']['total_tokens']} |",
        "| API 成本 | 不适用 | 未统计 |",
        "",
        "DeepSeek 时间来自 F2 历史成功记录的 `started_at` 与 `finished_at`，不是本阶段读取历史结果的耗时；本阶段没有重新调用模型。历史耗时可用于量级比较，但其持久化精度低于规则侧 `perf_counter`。API 成本未统计，因为实验没有冻结当时的计费单价和缓存计费口径。",
        "",
        "## 6. 典型案例",
        "",
    ])
    type_names = {
        "traditional_failed_deepseek_succeeded": "传统失败、DeepSeek 成功",
        "deepseek_failed_traditional_succeeded": "DeepSeek 失败、传统成功",
        "both_succeeded": "两者成功",
        "both_have_errors": "两者均有错误",
    }
    for case in cases:
        lines.append(
            f"- {type_names[case['case_type']]}：`{case['job_id']}`（{case['occupation_category']}，重点字段 {case['focus_field']}）。"
        )
    lines.extend([
        "",
        "详细输出和原因见 `error_cases.md`。",
        "",
        "## 7. 结论与协同架构",
        "",
        f"1. 学历：{_winner(t['education']['accuracy'], a['education']['accuracy'])}在本样本的 Accuracy 更高。",
        f"2. 经验：{_winner(t['experience']['accuracy'], a['experience']['accuracy'])}在本样本的 Accuracy 更高。",
        f"3. 专业技能：{_winner(t['skills']['professional']['micro']['f1'], a['skills']['professional']['micro']['f1'])}在本样本的 Micro F1 更高。",
        f"4. 软技能：{_winner(t['skills']['soft']['micro']['f1'], a['skills']['soft']['micro']['f1'])}在本样本的 Micro F1 更高。",
        "5. 传统规则速度快、可解释、输出稳定，适合学历、明确年限、已知标准技能和安全清洗；局限是词典覆盖不足、难理解职责中的隐含专业能力。",
        "6. DeepSeek 能识别复杂职责和跨行业能力短语，但可能漏提、过度抽取或产生颗粒度不一致；F2 的最低年数 Schema 也无法完整表达应届、实习和经验不限。",
        "7. JobInsight 适合采用“确定性清洗与标准字段规则 → LLM 复杂语义抽取 → F3 词表标准化与原文落地校验 → 规则冲突检测与人工复核”的协同架构。",
        "",
        "## 8. 图表与可复现性",
        "",
        "图表位于 `charts/`，混淆矩阵位于 `confusion_matrices/`。`run_evaluation.ps1` 可从人工复核工作簿和冻结预测重新计算全部指标。",
        "",
    ])
    return "\n".join(lines)


def _ppt_data(metrics: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    t = metrics["methods"]["traditional"]
    a = metrics["methods"]["deepseek"]
    lines = [
        "# 阶段汇报一 PPT 数据",
        "",
        "## 实验设置",
        "",
        "- 24 条真实招聘 JD，8 个职业，每类 3 条。",
        "- Ground Truth 由人工逐条复核。",
        "- 两种方法使用同一份 F1 cleaned_jd。",
        "- DeepSeek 复用 stage_f2_real_v2，本阶段 API 调用为 0。",
        "",
        "## 核心指标（百分比）",
        "",
        "| 指标 | 传统规则 | DeepSeek |",
        "|---|---:|---:|",
        f"| 学历 Accuracy | {t['education']['accuracy'] * 100:.2f} | {a['education']['accuracy'] * 100:.2f} |",
        f"| 经验 Accuracy | {t['experience']['accuracy'] * 100:.2f} | {a['experience']['accuracy'] * 100:.2f} |",
        f"| 专业技能 Micro Precision | {t['skills']['professional']['micro']['precision'] * 100:.2f} | {a['skills']['professional']['micro']['precision'] * 100:.2f} |",
        f"| 专业技能 Micro Recall | {t['skills']['professional']['micro']['recall'] * 100:.2f} | {a['skills']['professional']['micro']['recall'] * 100:.2f} |",
        f"| 专业技能 Micro F1 | {t['skills']['professional']['micro']['f1'] * 100:.2f} | {a['skills']['professional']['micro']['f1'] * 100:.2f} |",
        f"| 软技能 Micro Precision | {t['skills']['soft']['micro']['precision'] * 100:.2f} | {a['skills']['soft']['micro']['precision'] * 100:.2f} |",
        f"| 软技能 Micro Recall | {t['skills']['soft']['micro']['recall'] * 100:.2f} | {a['skills']['soft']['micro']['recall'] * 100:.2f} |",
        f"| 软技能 Micro F1 | {t['skills']['soft']['micro']['f1'] * 100:.2f} | {a['skills']['soft']['micro']['f1'] * 100:.2f} |",
        f"| 合并技能 Micro F1 | {t['skills']['combined']['micro']['f1'] * 100:.2f} | {a['skills']['combined']['micro']['f1'] * 100:.2f} |",
        "",
        "## 效率数据",
        "",
        "| 指标 | 传统规则 | DeepSeek |",
        "|---|---:|---:|",
        f"| 平均处理时间（ms/条） | {metrics['efficiency']['traditional']['average_processing_time_ms']:.3f} | {metrics['efficiency']['deepseek']['average_processing_time_ms']:.3f} |",
        f"| 总处理时间（ms） | {metrics['efficiency']['traditional']['total_processing_time_ms']:.3f} | {metrics['efficiency']['deepseek']['total_processing_time_ms']:.3f} |",
        f"| 平均 Token | 不适用 | {metrics['efficiency']['deepseek']['average_total_tokens']:.2f} |",
        f"| 总 Token | 不适用 | {metrics['efficiency']['deepseek']['total_tokens']} |",
        "",
        "## 可直接使用的结论",
        "",
        f"- 学历 Accuracy：{_winner(t['education']['accuracy'], a['education']['accuracy'])}更高。",
        f"- 经验 Accuracy：{_winner(t['experience']['accuracy'], a['experience']['accuracy'])}更高。",
        f"- 专业技能 Micro F1：{_winner(t['skills']['professional']['micro']['f1'], a['skills']['professional']['micro']['f1'])}更高。",
        f"- 软技能 Micro F1：{_winner(t['skills']['soft']['micro']['f1'], a['skills']['soft']['micro']['f1'])}更高。",
        "- 规则速度快且稳定，LLM 更能覆盖跨行业复杂能力；两者都需要标准化和原文校验。",
        "- 样本只有 24 条，结论仅代表本次分层实验。",
        "",
        "## 典型案例 job_id",
        "",
    ]
    for case in cases:
        lines.append(f"- {case['case_type']}：`{case['job_id']}`（{case['occupation_category']}）")
    lines.extend([
        "",
        "## 图表文件",
        "",
        "- `charts/education_experience_accuracy.png`",
        "- `charts/skill_micro_f1.png`",
        "- `charts/skill_precision_recall.png`",
        "- `charts/processing_time.png`",
        "",
    ])
    return "\n".join(lines)


def run_evaluation(
    *,
    ground_truth_export_path: str | Path,
    manifest_path: str | Path,
    traditional_path: str | Path,
    ai_path: str | Path,
    skill_config_path: str | Path,
    output_directory: str | Path,
) -> dict[str, Any]:
    output = Path(output_directory).resolve()
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    ground_truth_rows = _load_ground_truth(Path(ground_truth_export_path))
    traditional_rows = _read_jsonl(Path(traditional_path))
    ai_rows = _read_jsonl(Path(ai_path))
    manifest_samples = manifest.get("samples") or []
    manifest_index = _index_unique(manifest_samples, label="sample_manifest")
    truth_index = _index_unique(ground_truth_rows, label="Ground Truth workbook")
    traditional_index = _index_unique(traditional_rows, label="traditional_results")
    ai_index = _index_unique(ai_rows, label="ai_results")
    expected_ids = set(manifest_index)
    errors: list[str] = []
    if len(expected_ids) != 24:
        errors.append(f"Expected 24 manifest samples, found {len(expected_ids)}.")
    for label, index in (
        ("Ground Truth", truth_index),
        ("traditional", traditional_index),
        ("DeepSeek", ai_index),
    ):
        if set(index) != expected_ids:
            errors.append(
                f"{label} job_id set differs; missing={sorted(expected_ids-set(index))}, "
                f"extra={sorted(set(index)-expected_ids)}."
            )
    input_path = Path(str(manifest.get("input_file") or ""))
    cleaned = _load_cleaned_input(input_path)
    required_truth_columns = (
        "人工确认学历",
        "人工确认经验",
        "人工确认专业技能",
        "人工确认软技能",
    )
    for job_id in sorted(expected_ids):
        if job_id not in truth_index:
            continue
        truth = truth_index[job_id]
        if str(truth.get("review_status") or "").strip() != "已复核":
            errors.append(f"{job_id}: review_status is not 已复核.")
        for column in required_truth_columns:
            if not str(truth.get(column) or "").strip():
                errors.append(f"{job_id}: Ground Truth field is empty: {column}.")
        workbook_jd = str(truth.get("JD 原文（cleaned_jd）") or "").strip()
        if cleaned.get(job_id) != workbook_jd:
            errors.append(f"{job_id}: workbook JD differs from the frozen cleaned_jd.")
        if int(manifest_index[job_id].get("jd_length") or -1) != len(workbook_jd):
            errors.append(f"{job_id}: workbook JD length differs from sample_manifest.")
        occupation = str(truth.get("职业类别") or "").strip()
        if occupation != str(manifest_index[job_id].get("occupation_category") or "").strip():
            errors.append(f"{job_id}: occupation differs from sample_manifest.")
        if job_id in traditional_index and occupation != str(traditional_index[job_id].get("occupation_category") or ""):
            errors.append(f"{job_id}: traditional occupation mismatch.")
        if job_id in ai_index and occupation != str(ai_index[job_id].get("occupation_category") or ""):
            errors.append(f"{job_id}: DeepSeek occupation mismatch.")
    if errors:
        raise EvaluationInputError("Preflight failed:\n- " + "\n- ".join(errors))

    canonicalizer = F3SkillCanonicalizer(skill_config_path)
    ordered_ids = [str(row["job_id"]) for row in manifest_samples]
    records: list[dict[str, Any]] = []
    unknown_by_source: dict[str, dict[str, set[str]]] = {
        source: {"professional": set(), "soft": set()}
        for source in ("ground_truth", "traditional", "deepseek")
    }
    for job_id in ordered_ids:
        truth_row = truth_index[job_id]
        prediction_rows = {
            "traditional": traditional_index[job_id],
            "deepseek": ai_index[job_id],
        }
        truth_prof, unknown = normalize_skill_set(truth_row["人工确认专业技能"], canonicalizer)
        unknown_by_source["ground_truth"]["professional"].update(unknown)
        truth_soft, unknown = normalize_skill_set(truth_row["人工确认软技能"], canonicalizer)
        unknown_by_source["ground_truth"]["soft"].update(unknown)
        truth = {
            "education": normalize_education_label(truth_row["人工确认学历"]),
            "experience": normalize_experience_label(truth_row["人工确认经验"]),
            "professional_skills": truth_prof,
            "soft_skills": truth_soft,
        }
        predictions: dict[str, dict[str, Any]] = {}
        for method, row in prediction_rows.items():
            professional, unknown = normalize_skill_set(row.get("professional_skills"), canonicalizer)
            unknown_by_source[method]["professional"].update(unknown)
            soft, unknown = normalize_skill_set(row.get("soft_skills"), canonicalizer)
            unknown_by_source[method]["soft"].update(unknown)
            predictions[method] = {
                "education": normalize_education_label(row.get("education")),
                "experience": normalize_experience_label(row.get("experience")),
                "professional_skills": professional,
                "soft_skills": soft,
            }
        record: dict[str, Any] = {
            "job_id": job_id,
            "occupation_category": str(truth_row["职业类别"]),
            "jd": str(truth_row["JD 原文（cleaned_jd）"]),
            "ground_truth": truth,
            "predictions": predictions,
            "scores": {method: {} for method in METHODS},
        }
        for method in METHODS:
            for field in ("education", "experience"):
                exact = predictions[method][field] == truth[field]
                record["scores"][method][field] = {
                    "exact_match": exact,
                    "precision": 1.0 if exact else 0.0,
                    "recall": 1.0 if exact else 0.0,
                    "f1": 1.0 if exact else 0.0,
                }
            for group, key in (("professional", "professional_skills"), ("soft", "soft_skills")):
                record["scores"][method][group] = _set_score(predictions[method][key], truth[key])
        record["ground_truth_serializable"] = {
            "education": truth["education"],
            "experience": truth["experience"],
            "professional_skills": _compact_skills(truth_prof),
            "soft_skills": _compact_skills(truth_soft),
        }
        record["predictions_serializable"] = {}
        for method in METHODS:
            record["predictions_serializable"][method] = {
                "education": predictions[method]["education"],
                "experience": predictions[method]["experience"],
                "professional_skills": _compact_skills(predictions[method]["professional_skills"]),
                "soft_skills": _compact_skills(predictions[method]["soft_skills"]),
            }
        records.append(record)

    metrics: dict[str, Any] = {
        "experiment": "traditional_vs_deepseek_stage_report_1",
        "phase": "final_evaluation",
        "sample_count": 24,
        "preflight": {
            "passed": True,
            "unique_job_ids": 24,
            "ground_truth_reviewed": 24,
            "traditional_predictions": 24,
            "deepseek_predictions": 24,
            "jd_exact_matches": 24,
            "deepseek_calls": 0,
        },
        "normalization": {
            "education_version": "stage_g2_1_education_v1",
            "skill_version": canonicalizer.version,
            "unknown_skills_are_retained": True,
        },
        "methods": {method: {} for method in METHODS},
    }
    for method in METHODS:
        for field, labels in (("education", EDUCATION_CATEGORIES), ("experience", EXPERIENCE_CATEGORIES)):
            result = multiclass_metrics(
                [str(row["ground_truth"][field]) for row in records],
                [str(row["predictions"][method][field]) for row in records],
                labels,
            )
            metrics["methods"][method][field] = result
            _write_confusion_files(output, field, method, result["confusion_matrix"])
        metrics["methods"][method]["skills"] = {}
        for group in SKILL_GROUPS:
            if group == "professional":
                truth_sets = [row["ground_truth"]["professional_skills"] for row in records]
                predicted_sets = [row["predictions"][method]["professional_skills"] for row in records]
            elif group == "soft":
                truth_sets = [row["ground_truth"]["soft_skills"] for row in records]
                predicted_sets = [row["predictions"][method]["soft_skills"] for row in records]
            else:
                truth_sets = [
                    row["ground_truth"]["professional_skills"] | row["ground_truth"]["soft_skills"]
                    for row in records
                ]
                predicted_sets = [
                    row["predictions"][method]["professional_skills"]
                    | row["predictions"][method]["soft_skills"]
                    for row in records
                ]
            result, per_record = multilabel_metrics(truth_sets, predicted_sets)
            metrics["methods"][method]["skills"][group] = result
            for row, score in zip(records, per_record, strict=True):
                row["scores"][method][group] = score

    traditional_times = [float(row["processing_time_ms"]) for row in traditional_rows]
    ai_times = [float(row["processing_time_ms"]) for row in ai_rows if row.get("processing_time_ms") is not None]
    if len(ai_times) != 24:
        ai_timing = {
            "available": False,
            "records_with_time": len(ai_times),
            "average_processing_time_ms": None,
            "total_processing_time_ms": None,
            "note": "Historical DeepSeek timing is incomplete and was not estimated.",
        }
    else:
        ai_timing = {
            "available": True,
            "records_with_time": 24,
            "average_processing_time_ms": _round(sum(ai_times) / len(ai_times)),
            "total_processing_time_ms": _round(sum(ai_times)),
            "note": "Persisted F2 started_at/finished_at elapsed time; not phase-two read time.",
        }
    total_tokens = sum(int(row.get("total_tokens") or 0) for row in ai_rows)
    metrics["efficiency"] = {
        "traditional": {
            "available": True,
            "records_with_time": len(traditional_times),
            "average_processing_time_ms": _round(sum(traditional_times) / len(traditional_times)),
            "total_processing_time_ms": _round(sum(traditional_times)),
            "tokens": "not_applicable",
            "api_cost": "not_applicable",
            "timing_source": "phase-one perf_counter per record",
        },
        "deepseek": {
            **ai_timing,
            "average_total_tokens": _round(total_tokens / len(ai_rows)),
            "total_tokens": total_tokens,
            "prompt_tokens": sum(int(row.get("prompt_tokens") or 0) for row in ai_rows),
            "completion_tokens": sum(int(row.get("completion_tokens") or 0) for row in ai_rows),
            "api_cost": None,
            "api_cost_note": "Not calculated: the experiment did not freeze the applicable historical price and cache-billing basis.",
            "model_requested": sorted({str(row.get("model_requested") or "") for row in ai_rows}),
            "model_response": sorted({str(row.get("model_response") or "") for row in ai_rows}),
            "prompt_version": sorted({str(row.get("prompt_version") or "") for row in ai_rows}),
        },
        "timing_chart_allowed": len(ai_times) == 24,
    }
    metrics["normalization_audit"] = {
        source: {
            group: {
                "count": len(values),
                "skills": sorted(values, key=str.casefold),
            }
            for group, values in groups.items()
        }
        for source, groups in unknown_by_source.items()
    }

    cases = _select_error_cases(records)
    metrics["error_cases"] = [
        {
            "case_type": case["case_type"],
            "focus_field": case["focus_field"],
            "job_id": case["job_id"],
            "occupation_category": case["occupation_category"],
        }
        for case in cases
    ]
    output.mkdir(parents=True, exist_ok=True)
    _write_json(output / "comparison_metrics.json", metrics)
    _atomic_write(output / "comparison_report.md", _comparison_report(metrics, cases))
    _atomic_write(output / "ppt_data.md", _ppt_data(metrics, cases))
    _atomic_write(output / "error_cases.md", _error_cases_markdown(cases))
    serializable_records = []
    for row in records:
        serializable_records.append(
            {
                "job_id": row["job_id"],
                "occupation_category": row["occupation_category"],
                "ground_truth": row["ground_truth_serializable"],
                "traditional": row["predictions_serializable"]["traditional"],
                "deepseek": row["predictions_serializable"]["deepseek"],
                "scores": row["scores"],
            }
        )
    _atomic_write(
        output / "evaluation_records.jsonl",
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in serializable_records),
    )
    return metrics


__all__ = [
    "EvaluationInputError",
    "F3SkillCanonicalizer",
    "multiclass_metrics",
    "multilabel_metrics",
    "normalize_experience_label",
    "normalize_skill_set",
    "run_evaluation",
]
