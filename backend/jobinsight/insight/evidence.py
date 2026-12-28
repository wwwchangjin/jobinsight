"""Shared facts for market views, retrieval and resume matching."""

import json
import re
import unicodedata
from collections import Counter
from statistics import median, quantiles

from jobinsight.career.market import catalog_jobs, canonical, folded
from jobinsight.education import normalize_education
from jobinsight.services.data_service import LATEST_EXTRACTION_JOIN

CONTACT = re.compile(
    r"(?i)https?://\S+|(?<![\w.+-])[\w.+-]{1,128}@[\w.-]{1,255}|(?<![a-z0-9])sk-[\w-]{6,}|"
    r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d(?:[ -]?\d){8}(?!\d)|"
    r"(?<!\d)\d{17}[\dx](?!\d)|(?:联系地址|通讯地址|身份证号码?)\s*[:：]?\s*[\w. @+\-]{3,}|"
    r"(?:联系电话|电话|手机|微信|QQ)(?:号|号码)?\s*[:：]?\s*[a-z0-9_+][a-z0-9_.+\-]{2,}"
)


def redact(text):
    return CONTACT.sub("〔已隐藏〕", text or "")


def experience(raw, extracted=None):
    """Keep the literal type separate from a numeric minimum and flag conflicts."""
    text = unicodedata.normalize("NFKC", raw or "").strip()
    lower = upper = None
    if re.search(r"不限|无需经验|无经验要求|零经验", text):
        label = "经验不限"
    elif re.search(r"应届|在校|实习", text):
        label = "在校 / 应届"
    elif match := re.search(r"(\d+)\s*(?:-|~|至|到|—|–)\s*(\d+)\s*年", text):
        lower, upper = int(match[1]), int(match[2])
        label = f"{lower}–{upper} 年"
    elif match := re.search(r"(\d+)\s*年(?:以内|以下)", text):
        upper = int(match[1])
        label = f"{upper} 年以内"
    elif match := re.search(r"(\d+)\s*年", text):
        lower = int(match[1])
        label = f"{lower} 年以上"
    else:
        label = text or "未标注"
    conflict = False
    if extracted is not None:
        if lower is not None:
            conflict = lower != extracted
        elif upper is not None:
            conflict = extracted > upper
        elif label == "未标注":
            lower = extracted
            label = f"{lower} 年以上"
        elif label in ("经验不限", "在校 / 应届"):
            conflict = extracted > 0
    return dict(
        label=label, minimum=lower, maximum=upper, extracted=extracted, raw=text or None, conflict=conflict
    )


def normalized(value):
    return normalize_education(value).education_normalized


def load_jobs(catalog, job_id=None, source=None):
    jobs = {j["row_id"]: j for j in catalog_jobs(catalog, job_id, source, include_mentions=True)}
    with catalog.connect() as db:
        rows = db.execute(
            f"""SELECT j.id, j.salary_raw, j.salary_period, j.salary_min, j.salary_max,
            j.education, j.experience, j.employment_type, j.published_at, ds.dataset_type,
            e.education AS from_text, e.experience_years_min, e.status, e.prompt_version, e.model_response,
            c.cleaning_status, c.quality_flags_json,
            CASE WHEN c.cleaning_status='clean' THEN c.cleaned_jd
                 WHEN ds.dataset_type='synthetic_demo' AND j.source='boss_zhipin_synthetic'
                 THEN j.job_description END AS snippet
            FROM jobs j JOIN data_sources ds ON ds.name=j.source
            {LATEST_EXTRACTION_JOIN}
            LEFT JOIN cleaned_job_descriptions c ON c.id=(
                SELECT id FROM cleaned_job_descriptions WHERE source=j.source AND job_id=j.job_id
                ORDER BY updated_at DESC,id DESC LIMIT 1)
            WHERE ds.display_allowed=1 AND (? IS NULL OR j.job_id=?) AND (? IS NULL OR j.source=?)
            ORDER BY j.id""",
            (job_id, job_id, source, source),
        ).fetchall()
    results = []
    for row in rows:
        job = jobs.get(row["id"])
        if not job:
            continue
        a, b = normalized(row["education"]), normalized(row["from_text"])
        unknown = ("未标注", "其他")
        job.update(
            salary=row["salary_raw"],
            period=row["salary_period"],
            low=row["salary_min"],
            high=row["salary_max"],
            education=b if b not in unknown else a,
            listedEducation=row["education"],
            jdEducation=row["from_text"],
            educationConflict=a not in unknown and b not in unknown and a != b,
            experience=experience(row["experience"], row["experience_years_min"]),
            contract=row["employment_type"],
            published=row["published_at"],
            description=redact(row["snippet"]),
            dataset=row["dataset_type"],
            extraction=row["prompt_version"],
            model=row["model_response"],
            cleaning=row["cleaning_status"],
            flags=json.loads(row["quality_flags_json"] or "[]"),
        )
        results.append(job)
    return results


def card(job):
    return {
        key: job[key]
        for key in (
            "id",
            "source",
            "title",
            "company",
            "city",
            "category",
            "salary",
            "period",
            "education",
            "experience",
            "detailStatus",
        )
    }


def excerpt(text, terms, length=156):
    """Return a contiguous quote with original punctuation and whitespace."""
    if not text:
        return ""
    where = [match.start() for term in terms if term and (match := re.search(re.escape(term), text, re.I))]
    spot = min(where, default=0)
    first = max(0, min(spot - length // 4, len(text) - length))
    return text[first : first + length].strip()


def monthly(job):
    if job["period"] == "month" and job["low"] and job["high"] and 0 < job["low"] <= job["high"]:
        return (job["low"] + job["high"]) / 2
    return None


def distribution(jobs, field):
    counts = Counter(field(j) or "未标注" for j in jobs)
    return [dict(label=k, count=v) for k, v in counts.most_common()]


def summary(jobs):
    salaries = sorted(s for j in jobs if (s := monthly(j)) is not None)
    if len(salaries) >= 4:
        lower, _, upper = quantiles(salaries, n=4, method="inclusive")
    else:
        lower = upper = None
    counts = Counter(s["canonicalKey"] for j in jobs for s in j["skills"])
    return dict(
        total=len(jobs),
        full=sum(j["detailStatus"] == "full_jd" for j in jobs),
        clean=sum(bool(j["description"]) for j in jobs),
        extracted=sum(bool(j["extraction"]) for j in jobs),
        assessable=sum(bool(j["skills"]) for j in jobs),
        skills=len(counts),
        pairs=sum(counts.values()),
        monthly=len(salaries),
        mid=round(median(salaries)) if salaries else None,
        p25=round(lower) if lower is not None else None,
        p75=round(upper) if upper is not None else None,
    )


def market(jobs):
    categories = []
    for item in distribution(jobs, lambda j: j["category"]):
        subset = [j for j in jobs if (j["category"] or "未标注") == item["label"]]
        professional = Counter(s["name"] for j in subset for s in j["skills"] if s["type"] == "professional")
        top = [dict(name=skill, count=n) for skill, n in professional.most_common(5)]
        categories.append(dict(label=item["label"], **summary(subset), top=top))
    counts, groups, names = Counter(), Counter(), {}
    for job in jobs:
        for skill in job["skills"]:
            key = skill["canonicalKey"]
            names.setdefault(key, skill)
            counts[key] += 1
            groups[skill["group"]] += 1
    demand = [
        dict(key=key, name=names[key]["name"], type=names[key]["type"], count=count)
        for key, count in counts.most_common()
    ]
    return dict(
        **summary(jobs),
        categories=categories,
        demand=demand,
        skillGroups=[dict(label=key, count=count) for key, count in groups.most_common()],
        education=distribution(jobs, lambda j: "标注冲突" if j["educationConflict"] else j["education"]),
        experience=distribution(
            jobs, lambda j: "标注冲突" if j["experience"]["conflict"] else j["experience"]["label"]
        ),
        periods=distribution(jobs, lambda j: j["period"]),
        sources=distribution(jobs, lambda j: j["source"]),
        cities=distribution(jobs, lambda j: j["city"]),
        datasets=sorted({j["dataset"] for j in jobs}),
    )


def associations(jobs, skill, occupation=None):
    """Report n(A∩B), n(A∩B)/n(A), and lift; never count a repeated pair twice."""
    pool = [j for j in jobs if j["skills"] and (not occupation or j["category"] == occupation)]
    index, labels, types = {}, {}, {}
    for i, job in enumerate(pool):
        for s in job["skills"]:
            key = s["canonicalKey"]
            labels.setdefault(key, s["name"])
            types[key] = s["type"]
            index.setdefault(key, set()).add(i)
    order = sorted(index, key=lambda k: (-len(index[k]), k))
    selected = (
        canonical(skill or "")
        if skill
        else next((key for key in order if types[key] == "professional"), next(iter(order), ""))
    )
    rows = []
    target = index.get(selected, set())
    for other in order:
        overlap = target.intersection(index[other])
        if selected == other or not overlap:
            continue
        rows.append(
            dict(
                name=labels[other],
                key=other,
                count=len(overlap),
                total=len(index[other]),
                conditional=round(100 * len(overlap) / len(target), 1),
                lift=round(len(overlap) * len(pool) / (len(target) * len(index[other])), 2),
            )
        )
    options = [dict(key=k, name=labels[k], count=len(index[k]), type=types[k]) for k in order]
    return dict(
        total=len(pool),
        options=options,
        selected=selected,
        count=len(target),
        related=sorted(rows, key=lambda r: (-r["count"], -r["lift"], r["key"])),
        jobs=[
            dict(**card(pool[i]), keys=[s["canonicalKey"] for s in pool[i]["skills"]]) for i in sorted(target)
        ],
    )


def search_catalog(
    jobs,
    search=None,
    city=None,
    education=None,
    assessable=False,
    skill=None,
    entry=False,
    sort="default",
    ranked=None,
    *,
    full_only=False,
):
    """Filter before pagination. Keep distinct source IDs even when a job ID is reused."""
    by_id = {job["row_id"]: job for job in jobs}
    query = folded(search or "")

    def matches(job):
        if full_only and (job.get("detailStatus") != "full_jd" or not job.get("description")):
            return False
        if city and (job["city"] or "未标注") != city:
            return False
        level = "标注冲突" if job["educationConflict"] else job["education"]
        if education and level != education:
            return False
        if entry and (
            job["experience"]["label"] not in ("经验不限", "在校 / 应届", "1 年以内")
            or job["experience"]["conflict"]
        ):
            return False
        if assessable and not job["skills"]:
            return False
        keys = {s["canonicalKey"] for s in job["skills"]}
        if skill and canonical(skill) not in keys:
            return False
        if not query or ranked is not None or canonical(query) in keys:
            return True
        return any(
            query in folded(job.get(k) or "") for k in ("title", "category", "company", "industry", "city")
        )

    ordered = [by_id[j] for j in ranked if j in by_id] if ranked is not None else jobs
    selected = [j for j in ordered if matches(j)]
    if sort == "salary":
        selected.sort(key=lambda j: -(monthly(j) or 0))
    elif sort == "recent":
        selected.sort(key=lambda j: j["row_id"], reverse=True)
    elif sort == "skills":
        selected.sort(key=lambda j: -len(j["skills"]))
    return [j["row_id"] for j in selected]
