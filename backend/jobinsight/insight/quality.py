"""Coverage, provenance and account-scoped annotations for ambiguous evidence."""

from collections import Counter
from typing import Literal

from pydantic import Field

from jobinsight.career.store import Payload, Problem, digest, encode, now
from jobinsight.services.data_service import LATEST_EXTRACTION_JOIN, NORMALIZATION_VERSION
from .evaluation import supplementary
from .evidence import card, excerpt, load_jobs, redact, summary

STATUSES = {
    "unclassified_skill": "技能词典暂时没有对应类别",
    "overly_broad_without_context": "描述过于宽泛",
    "ambiguous_context_do_not_merge": "缩写或名称存在多个含义",
    "cross_type_duplicate_deduped_in_statistics": "同一技能在不同类型重复出现",
}
TYPES = ("skill", "education", "experience", "cleaning")


def rows(catalog):
    with catalog.connect() as db:
        return db.execute(
            f"""SELECT j.id,n.original_skill,n.normalized_skill,n.skill_type,
            n.normalization_reason,n.quality_status,n.normalization_version
            FROM jobs j JOIN data_sources ds ON ds.name=j.source
            {LATEST_EXTRACTION_JOIN}
            JOIN normalized_skills n ON n.job_db_id=j.id AND n.extraction_id=e.id
                AND n.source=j.source AND n.job_id=j.job_id AND e.job_db_id=j.id
                AND n.normalization_version=? AND n.prompt_version=e.prompt_version
                AND (n.prompt_version='stage_f2_real_v2' OR
                    (n.prompt_version='studio_rules_v1' AND ds.dataset_type='synthetic_demo') OR
                     (n.prompt_version='classroom_rules_v1' AND j.source='beijing_open_20251201'
                      AND ds.dataset_type='historical_open_data'))
            WHERE ds.display_allowed=1 ORDER BY j.id,n.id""",
            (NORMALIZATION_VERSION,),
        ).fetchall()


def provenance(catalog):
    jobs = load_jobs(catalog)
    with catalog.connect() as db:
        sources = [
            dict(r)
            for r in db.execute("""SELECT ds.name,ds.kind,ds.dataset_type AS dataset,
                  ds.license_status AS license, ds.collection_allowed AS collect,
                  ds.llm_processing_allowed AS llm,COUNT(j.id) AS jobs
                  FROM data_sources ds JOIN jobs j ON ds.name=j.source WHERE ds.display_allowed=1
                  GROUP BY ds.id ORDER BY ds.name""")
        ]
        runs = [
            dict(r)
            for r in db.execute("""SELECT ds.name AS source,cr.started_at AS started,
                cr.status,cr.pages_attempted AS pages,cr.items_fetched AS incoming,
                cr.jobs_inserted AS inserted,cr.duplicates FROM collection_runs cr
                JOIN data_sources ds ON ds.id=cr.source_id WHERE ds.display_allowed=1 ORDER BY cr.started_at DESC""")
        ]
        tokens = db.execute(f"""SELECT COALESCE(SUM(e.total_tokens),0) FROM jobs j
                JOIN data_sources ds ON ds.name=j.source {LATEST_EXTRACTION_JOIN}
                WHERE ds.display_allowed=1""").fetchone()[0]
    skills = Counter(row["quality_status"] for row in rows(catalog))
    conflicts = dict(
        education=sum(j["educationConflict"] for j in jobs),
        experience=sum(j["experience"]["conflict"] for j in jobs),
        cleaning=sum(bool(j["cleaning"]) and j["cleaning"] != "clean" for j in jobs),
        skill=skills["needs_review"],
    )
    models = Counter((job["model"], job["extraction"]) for job in jobs if job["extraction"])
    history = dict(
        total=len(runs),
        incoming=sum(r["incoming"] for r in runs),
        duplicates=sum(r["duplicates"] for r in runs),
        inserted=sum(r["inserted"] for r in runs),
        successful=sum(r["status"] == "success" for r in runs),
        recent=runs[:30],
    )
    return dict(
        summary=summary(jobs),
        conflicts=conflicts,
        history=history,
        sources=sources,
        tokens=tokens,
        normalized={key: skills[key] for key in ("accepted", "needs_review", "filtered")},
        models=[dict(model=k[0], prompt=k[1], count=n) for k, n in models.items()],
        **(
            supplementary()
            if any(s["name"] == "boss_zhipin" for s in sources)
            else dict(publicData=None, benchmark=None)
        ),
    )


def queue(catalog):
    jobs = {j["row_id"]: j for j in load_jobs(catalog)}
    entries = {}

    def add(job, kind, before, after, reason, quote):
        body = dict(
            job=card(job), kind=kind, before=redact(before), after=redact(after), reason=reason, quote=quote
        )
        # Changing the evidence invalidates its annotation.
        key = digest(encode([body, job["extraction"], job["cleaning"], NORMALIZATION_VERSION]))
        entries[key] = dict(key=key, **body)

    for j in jobs.values():
        if j["educationConflict"]:
            add(
                j,
                "education",
                j["listedEducation"],
                j["jdEducation"],
                "列表与正文的学历标注不一致",
                excerpt(j["description"], [j["jdEducation"], "学历"]),
            )
        if j["experience"]["conflict"]:
            add(
                j,
                "experience",
                j["experience"]["label"],
                f"提取下限 {j['experience']['extracted']} 年",
                "列表经验区间与正文提取的最低年限不一致",
                excerpt(j["description"], ["经验", "年"]),
            )
        if j["cleaning"] and j["cleaning"] != "clean":
            add(j, "cleaning", "原始描述", j["cleaning"], "清洗未通过，已从技能统计中隔离", "")
    for row in rows(catalog):
        job = jobs.get(row["id"])
        if not job or row["quality_status"] != "needs_review":
            continue
        name = row["original_skill"] or ""
        reason = "、".join(msg for key, msg in STATUSES.items() if key in (row["normalization_reason"] or ""))
        found = bool(name and name.casefold() in job["description"].casefold())
        add(
            job,
            "skill",
            name,
            row["normalized_skill"] or name,
            reason or "需要人工确认技能含义",
            excerpt(job["description"], [name]) if found else "",
        )
    return entries


class Review(Payload):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: Literal["agree", "reject", "unsure", "pending"]
    version: int = Field(default=0, ge=0, le=2147483647)


def review_page(store, owner, kind, state, offset, limit, occupation):
    entries = queue(store.catalog)
    if owner:
        with store.private.connect() as db:
            decisions = {
                r["evidence"]: r for r in db.execute("SELECT * FROM evidence_reviews WHERE owner=?", (owner,))
            }
    else:
        decisions = {}
    result = []
    counts = Counter()
    for key, item in entries.items():
        if (kind and item["kind"] != kind) or (occupation and item["job"]["category"] != occupation):
            continue
        record = decisions.get(key)
        decision = record["decision"] if record else "pending"
        counts[decision] += 1
        if not state or state == decision:
            result.append(dict(**item, state=decision, version=record["version"] if record else 0))
    return dict(
        total=len(result),
        items=result[offset : offset + limit],
        offset=offset,
        limit=limit,
        counts={name: counts[name] for name in ("pending", "agree", "reject", "unsure")},
    )


def save_review(store, owner, data):
    if data.key not in queue(store.catalog):
        raise Problem(409, "conflict")
    with store.private.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute(
            "SELECT version FROM evidence_reviews WHERE owner=? AND evidence=?", (owner, data.key)
        ).fetchone()
        if (current[0] if current else 0) != data.version:
            raise Problem(409, "conflict")
        db.execute(
            """INSERT INTO evidence_reviews(owner,evidence,decision,version,updated)
            VALUES(?,?,?,?,?) ON CONFLICT(owner,evidence) DO UPDATE SET
            decision=excluded.decision,version=excluded.version,updated=excluded.updated""",
            (owner, data.key, data.state, data.version + 1, now()),
        )
    return dict(state=data.state, version=data.version + 1)
