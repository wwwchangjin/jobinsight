"""Read-only experiments over the team's existing local artifacts.

The only outward representation is aggregate counts and scores. No CSV
contact field, reference answer, raw job ID or evaluation text is returned.
"""

from collections import Counter
import csv
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
from random import Random
from statistics import median

from jobinsight.config import PROJECT_ROOT


def public_snapshot(path):
    forms, months = Counter(), Counter()
    lengths = []
    openings = known = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"用工形式", "登记开始时间", "岗位要求", "招聘人数"}.issubset(reader.fieldnames or []):
            raise ValueError("unexpected columns")
        for item in reader:
            form = (item["用工形式"] or "").strip()
            forms[form if form in ("全职", "兼职", "临时", "小时工") else "其他"] += 1
            text = (item["岗位要求"] or "").strip()
            lengths.append(len(text))
            number = (item["招聘人数"] or "").strip()
            if number.isdecimal() and len(number) < 7:
                openings += int(number)
                known += 1
            try:
                month = datetime.strptime(item["登记开始时间"], "%d/%m/%Y").strftime("%Y-%m")
            except (TypeError, ValueError):
                continue
            months[month] += 1
    if not lengths:
        raise ValueError("empty snapshot")
    return dict(
        records=len(lengths),
        openings=openings,
        knownOpenings=known,
        medianLength=median(lengths),
        short=sum(x <= 20 for x in lengths),
        long=sum(x >= 100 for x in lengths),
        forms=[dict(label=k, count=v) for k, v in forms.most_common()],
        months=[dict(label=k, count=v) for k, v in sorted(months.items())],
        date="2025-12-01",
        provider="北京市公共数据开放平台 · 单位招聘岗位信息",
    )


def skill_set(fields, name):
    def split(value):
        return {s for s in value.split("；") if s and s != "无"}

    if name == "combined":
        return split(fields["professional_skills"]) | split(fields["soft_skills"])
    return split(fields[name + "_skills"])


def scores(triples):
    tp = sum(t[0] for t in triples)
    fp = sum(t[1] for t in triples)
    fn = sum(t[2] for t in triples)
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=round(100 * tp / (tp + fp or 1), 2),
        recall=round(100 * tp / (tp + fn or 1), 2),
        f1=round(200 * tp / (2 * tp + fp + fn or 1), 2),
    )


def experiment(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not rows or len({r["job_id"] for r in rows}) != len(rows):
        raise ValueError("invalid labeled sample")
    methods = ("traditional", "deepseek", "union")
    predictions = {m: {} for m in methods}
    for group in ("professional", "soft", "combined"):
        for m in methods:
            results = []
            for row in rows:
                truth = skill_set(row["ground_truth"], group)
                got = (
                    skill_set(row["traditional"], group) | skill_set(row["deepseek"], group)
                    if m == "union"
                    else skill_set(row[m], group)
                )
                cmp = (len(got & truth), len(got - truth), len(truth - got))
                if m != "union":
                    expected = row["scores"][m][group]
                    if cmp != (expected["tp"], expected["fp"], expected["fn"]):
                        raise ValueError("counts differ from reference")
                results.append(cmp)
            predictions[m][group] = results

    def summarize(indices):
        summary = {}
        for m in methods:
            metric = {group: scores([values[i] for i in indices]) for group, values in predictions[m].items()}
            if m != "union":
                for col in ("education", "experience"):
                    hits = sum(int(rows[i]["scores"][m][col]["exact_match"]) for i in indices)
                    metric[col] = round(100 * hits / len(indices), 2)
            summary[m] = metric
        return summary

    # Paired bootstrap preserves which methods saw the same person-labeled posting.
    random = Random(1616)
    deltas = []
    for _ in range(1000):
        sample = random.choices(range(len(rows)), k=len(rows))
        base, llm = (scores([predictions[m]["combined"][i] for i in sample])["f1"] for m in methods[:2])
        deltas.append(round(llm - base, 2))
    deltas.sort()
    by_group = []
    for category in sorted({r["occupation_category"] for r in rows}):
        positions = [i for i, r in enumerate(rows) if r["occupation_category"] == category]
        by_group.append(dict(label=category, count=len(positions), metrics=summarize(positions)))
    return dict(
        count=len(rows),
        metrics=summarize(range(len(rows))),
        categories=by_group,
        deltaInterval=[deltas[24], deltas[974]],
        repetitions=len(deltas),
    )


@lru_cache(maxsize=4)
def cached(name, stamp):
    fn, file = {
        "publicData": (public_snapshot, "data/raw/beijing_jobs_2025-12-01.csv"),
        "benchmark": (experiment, "reports/stage_report1_comparison/evaluation_records.jsonl"),
    }[name]
    return fn(PROJECT_ROOT / file)


def supplementary(root=PROJECT_ROOT):
    result = {}
    for name, file in (
        ("publicData", "data/raw/beijing_jobs_2025-12-01.csv"),
        ("benchmark", "reports/stage_report1_comparison/evaluation_records.jsonl"),
    ):
        path = Path(root) / file
        try:
            result[name] = (
                cached(name, path.stat().st_mtime_ns)
                if root == PROJECT_ROOT
                else (public_snapshot(path) if name == "publicData" else experiment(path))
            )
        except (OSError, TypeError, ValueError, KeyError, csv.Error):
            result[name] = None
    return result


def retrieval_queries(jobs, root=PROJECT_ROOT):
    """Keep query construction separate from the catalog and scoring functions."""
    if not jobs:
        return "", []
    try:
        if all(j["source"] == "studio_synthetic" for j in jobs):
            with (root / "data/synthetic/studio/retrieval.json").open(encoding="utf-8") as f:
                return "synthetic", [(r["query"], r["expected"]) for r in json.load(f)]
        if not all(j["source"] == "boss_zhipin" for j in jobs):
            return "", []
        # Use human labels, in their original order, and no role, location or ID in a query.
        # Keep the lookup local. Only aggregate ranks may be exported for this set.
        path = root / "reports/stage_report1_comparison/evaluation_records.jsonl"
        available = {j["id"] for j in jobs}
        pairs, seen = [], set()
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            target = row["job_id"]
            if target in seen:
                return "", []
            seen.add(target)
            labels = row["ground_truth"]["professional_skills"]
            terms = list(dict.fromkeys(s.strip() for s in labels.split("；") if s.strip() not in ("", "无")))
            if target in available and terms:
                pairs.append((" ".join(terms[:3]), target))
        return "annotated", pairs
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "", []


def rank_metrics(ranks):
    return dict(
        hit1=sum(r == 1 for r in ranks),
        hit3=sum(1 for r in ranks if r and r <= 3),
        hit5=sum(1 for r in ranks if r and r <= 5),
        mrr=round(sum(1 / r for r in ranks if r) / len(ranks), 3),
    )


def retrieval_check(jobs, knowledge, root=PROJECT_ROOT):
    """Measure target recovery. A zero-similarity posting never counts as a hit."""
    mode, pairs = retrieval_queries(jobs, root)
    if not pairs:
        return None
    index = knowledge.snapshot(jobs)
    candidates = set(range(len(jobs)))
    rows = []
    methods = {"BM25": [], "TF-IDF 余弦": [], "RRF 融合": []}
    for query, target in pairs:
        for ranks, scores in zip(methods.values(), index.scores(query, candidates)):
            order = sorted((i for i, v in scores.items() if v > 0), key=lambda i: (-scores[i], i))
            position = next((p for p, i in enumerate(order, 1) if jobs[i]["id"] == target), None)
            ranks.append(position)
        if mode == "synthetic":
            rows.append(
                dict(
                    query=query,
                    expected=target,
                    rank=position,
                    first=jobs[order[0]]["title"] if order else "未命中",
                )
            )
    results = [dict(label=name, **rank_metrics(values)) for name, values in methods.items()]
    return dict(
        mode=mode,
        candidates=len(jobs),
        count=len(pairs),
        items=rows,
        methods=results,
        **rank_metrics(methods["RRF 融合"]),
    )
