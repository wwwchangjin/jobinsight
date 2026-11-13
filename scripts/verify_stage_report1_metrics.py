from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any


def _skills(value: str) -> set[str]:
    text = str(value or "").strip()
    if not text or text == "无":
        return set()
    return {item.strip() for item in text.split("；") if item.strip()}


def _safe_div(numerator: int, denominator: int) -> float:
    return 0.0 if denominator == 0 else numerator / denominator


def _micro(records: list[dict[str, Any]], method: str, groups: tuple[str, ...]) -> dict[str, float | int]:
    tp = fp = fn = 0
    for row in records:
        actual: set[str] = set()
        predicted: set[str] = set()
        for group in groups:
            actual |= _skills(row["ground_truth"][f"{group}_skills"])
            predicted |= _skills(row[method][f"{group}_skills"])
        tp += len(actual & predicted)
        fp += len(predicted - actual)
        fn += len(actual - predicted)
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def verify(metrics_path: Path, records_path: Path) -> dict[str, Any]:
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    records = [
        json.loads(line)
        for line in records_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    errors: list[str] = []
    if len(records) != 24 or len({row["job_id"] for row in records}) != 24:
        errors.append("Evaluation records are not 24 unique jobs.")
    for method in ("traditional", "deepseek"):
        for field in ("education", "experience"):
            accuracy = sum(
                row[method][field] == row["ground_truth"][field]
                for row in records
            ) / len(records)
            published = float(metrics["methods"][method][field]["accuracy"])
            if not math.isclose(accuracy, published, abs_tol=1e-6):
                errors.append(f"{method}/{field} accuracy mismatch.")
            total = int(metrics["methods"][method][field]["confusion_matrix"]["total"])
            if total != 24:
                errors.append(f"{method}/{field} confusion total is {total}, not 24.")
        for group, groups in (
            ("professional", ("professional",)),
            ("soft", ("soft",)),
            ("combined", ("professional", "soft")),
        ):
            computed = _micro(records, method, groups)
            published = metrics["methods"][method]["skills"][group]["micro"]
            for key in ("tp", "fp", "fn"):
                if int(computed[key]) != int(published[key]):
                    errors.append(f"{method}/{group} {key} mismatch.")
            for key in ("precision", "recall", "f1"):
                if not math.isclose(float(computed[key]), float(published[key]), abs_tol=1e-6):
                    errors.append(f"{method}/{group} {key} mismatch.")
    if metrics["preflight"]["deepseek_calls"] != 0:
        errors.append("Phase-two evaluation unexpectedly reports DeepSeek calls.")
    if errors:
        raise RuntimeError("Metric verification failed:\n- " + "\n- ".join(errors))
    return {
        "verified": True,
        "records": len(records),
        "multiclass_confusion_totals": 4,
        "multilabel_micro_metric_groups": 6,
        "deepseek_calls": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Independently verify published comparison metrics.")
    parser.add_argument("--metrics", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.metrics, args.records), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

