"""Ephemeral integration of applicant-supplied vacancies. No disk or network writes."""

from collections import Counter
import csv
from io import StringIO
import json
import threading

from pydantic import Field

from jobinsight.career.market import clean_skills
from jobinsight.career.store import Problem
from jobinsight.cleaning import clean_text
from jobinsight.quality.jd_cleaning import clean_jd_text
from jobinsight.skill_keys import canonical, folded
from . import evidence, resume, target
from .learning import resources

LIMIT = threading.BoundedSemaphore(2)
MAX_BYTES = 512 * 1024
MAX_ROWS = 100
COLUMNS = {
    "title": ("职位", "岗位", "名称", "岗位名称", "职位名称", "招聘岗位", "title", "job_title", "position"),
    "description": (
        "岗位描述",
        "岗位职责",
        "职位描述",
        "职位要求",
        "岗位要求",
        "任职要求",
        "技能要求",
        "招聘要求",
        "工作内容",
        "要求",
        "描述",
        "jd",
        "description",
        "job_description",
        "requirements",
        "skills",
    ),
    "company": ("公司", "用人单位", "企业名称", "公司名称", "单位名称", "company", "company_name"),
    "city": ("工作城市", "城市", "工作地点", "city", "location"),
    "category": (
        "领域",
        "方向",
        "职业方向",
        "职业类别",
        "职业分类",
        "category",
        "occupation",
        "occupation_category",
    ),
    "education": ("学历", "学历要求", "education"),
    "experience": ("经验", "经验要求", "工作经验", "experience"),
}
LOOKUP = {key: name for name, keys in COLUMNS.items() for key in keys}


def decode(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("gb18030")
    if "\x00" in text or not text.strip():
        raise ValueError("empty table")
    return text


def as_rows(text, kind):
    if kind == "json":
        payload = json.loads(text)
        if isinstance(payload, dict):
            payload = payload.get("items")
        if not isinstance(payload, list):
            raise Problem(422, "invalid_table")
        yield from payload
        return
    if kind != "csv":
        raise Problem(415, "invalid_table")
    first = text.splitlines()[0]
    delimiter = "\t" if "\t" in first else ";" if ";" in first and "," not in first else ","
    reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = next(reader, None)
    if not header or len(header) > 60 or len(set(folded(label) for label in header)) != len(header):
        raise Problem(422, "table_header")
    keys = {LOOKUP.get(folded(name)) for name in header}
    if not {"title", "description"}.issubset(keys):
        raise Problem(422, "table_header")
    for fields in reader:
        if not fields or not any(cell.strip() for cell in fields):
            continue
        yield dict(zip(header, fields)) if len(fields) == len(header) else None


def map_fields(row):
    if not isinstance(row, dict) or len(row) > 60:
        raise ValueError("invalid row")
    data = {}
    for field, value in row.items():
        name = LOOKUP.get(folded(field))
        if not name or value is None:
            continue
        if name == "description" and isinstance(value, list) and all(isinstance(v, str) for v in value):
            value = "、".join(value)
        if not isinstance(value, str):
            raise ValueError("non-text field")
        value.encode("utf-8")  # Reject non-Unicode surrogate code points from JSON escapes.
        if value.strip():
            if name == "description":
                data[name] = (data.get(name, "") + "\n" + value.strip()).strip()
            elif name in data and data[name] != value.strip():
                raise ValueError("inconsistent duplicate columns")
            else:
                data[name] = value.strip()
    return data


def label(value):
    if not value:
        return None
    value = target.safe_label(value)
    if len(value) > 100 or value[0] in "=+@-" or evidence.redact(value) != value:
        raise ValueError("invalid label")
    return value


def parse_file(data, kind, jobs):
    if len(data) > MAX_BYTES:
        raise Problem(413, "table_too_large")
    try:
        return integrate(as_rows(decode(data), kind), jobs)
    except (ValueError, csv.Error, RecursionError):
        raise Problem(422, "invalid_table") from None


def integrate(rows, jobs):
    vocabulary = target.prepare(jobs)
    categories = {j["category"] for j in jobs if j.get("category")}
    retained, skipped, seen = [], [], {}
    redactions = 0
    count = 0
    for count, row in enumerate(rows, 1):
        if count > MAX_ROWS:
            raise Problem(413, "table_rows")

        def skip(reason, duplicate=None):
            skipped.append(dict(row=count, reason=reason, duplicate=duplicate))

        try:
            fields = map_fields(row)
            title = label(clean_text(fields.get("title")))
            company = label(clean_text(fields.get("company")))
            city = label(clean_text(fields.get("city")))
        except ValueError:
            skip("fields")
            continue
        raw = fields.get("description", "")
        if not title or not clean_text(raw):
            skip("missing")
            continue
        if len(raw) > 8000:
            skip("long")
            continue
        cleaned = clean_jd_text(raw)
        text = evidence.redact(cleaned.cleaned_jd)
        redactions += int(text != cleaned.cleaned_jd or "direct_contact_redacted" in cleaned.quality_flags)
        if not text.strip():
            skip("missing")
            continue
        category = fields.get("category") if fields.get("category") in categories else None
        info = target.extract(text, vocabulary, snippets=False)
        # Never pass through free-text fields for education/experience.
        education = target.conditions(fields.get("education", "")[:100])[0]
        experience = target.OPEN
        if supplied := fields.get("experience", "")[:100]:
            experience = target.conditions(supplied + " 工作经验")[1]
            if supplied == "不限":
                experience = "经验不限"
        if fields.get("education") == "不限":
            education = "学历不限"
        if education == target.OPEN:
            education = info["education"]
        if experience == target.OPEN:
            experience = info["experience"]
        key = (
            folded(title),
            folded(company or ""),
            folded(city or ""),
            category,
            education,
            experience,
            folded(text),
        )
        if key in seen:
            skip("duplicate", seen[key])
            continue
        seen[key] = count
        hints = info["skills"]
        required = [dict(name=h["name"], type=h["type"]) for h in hints if not h["optional"]]
        if not required:
            skip("optional" if hints else "unknown")
            continue
        if info["truncated"]:
            skip("too_many_skills")
            continue
        try:
            vacancy = target.PersonalTarget(
                title=title, category=category, skills=required, education=education, experience=experience
            )
            vacancy.job()
        except (ValueError, Problem):
            skip("fields")
            continue
        retained.append(dict(row=count, company=company, city=city, target=vacancy.model_dump(), hints=hints))
    if not count:
        raise Problem(422, "invalid_table")
    return dict(total=count, items=retained, skipped=skipped, redacted=redactions)


class Rank(resume.Candidate):
    targets: list[target.PersonalTarget] = Field(min_length=1, max_length=MAX_ROWS)


def rank(data):
    known = {canonical(s) for s in clean_skills(data.skills)}
    if not known:
        raise Problem(422, "unprocessable_request")
    positions = []
    demand = Counter()
    for index, vacancy in enumerate(data.targets):
        result = resume.compare(vacancy.job(), data, known)
        missing = [s["name"] for s in result["gaps"]]
        demand.update(missing)
        positions.append(
            dict(
                index=index,
                score=result["score"],
                earned=result["earned"],
                checks=result["checks"],
                matched=[s["name"] for s in result["matched"]],
                gaps=missing,
                sparse=result["sparse"],
            )
        )
    positions.sort(key=lambda x: (-x["score"], -x["earned"], x["index"]))
    return dict(
        ranking=positions,
        gaps=[dict(name=name, count=n, resources=resources(name)) for name, n in demand.most_common(8)],
    )
