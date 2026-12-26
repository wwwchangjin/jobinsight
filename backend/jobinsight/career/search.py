"""Optional Qwen search for a small SQLite catalog. API requests never build the index."""
import json
import math
import os
import re
from collections import defaultdict

import requests
from fastapi import Depends

from .identity import career_context
from .market import catalog_jobs, folded
from .store import Problem, Store, digest, encode, now

MODEL = "text-embedding-v4"
URL = "https://maas.qianwenaiapi.com/compatible-mode/v1/embeddings"


def redact(text):
    return re.sub(r"(?i)https?://\S+|[\w.+-]+@[\w.-]+|(?<!\d)1[3-9]\d{9}(?!\d)|sk-[\w-]{12,}"
                  r"|(?:bearer|password|api[_-]?key|token)[ :=]+[^\s,;]+", "[已隐藏]", text)


def unit(vector):
    if len(vector) != 1024:
        raise ValueError("dimension")
    norm = math.hypot(*vector)
    if not norm or not math.isfinite(norm):
        raise ValueError("norm")
    return [x / norm for x in vector]


def embed(texts):
    key = os.getenv("JOBINSIGHT_QWEN_KEY", "").strip()
    if not key:
        raise Problem(503, "ai_not_configured")
    vectors = []
    for start in range(0, len(texts), 10):
        batch = [redact(t) for t in texts[start:start+10]]
        try:
            response = requests.post(URL, headers={"Authorization": "Bearer " + key},
                                     json=dict(model=MODEL, dimensions=1024, input=batch),
                                     timeout=12, allow_redirects=False)
            response.raise_for_status()
            rows = sorted(response.json()["data"], key=lambda row: row["index"])
            if [r["index"] for r in rows] != list(range(len(batch))):
                raise ValueError("batch")
            vectors.extend(unit(row["embedding"]) for row in rows)
        except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError):
            raise Problem(502, "upstream_error") from None
    return vectors


def document(job):
    fields = [job[k] for k in ("title", "category", "city", "industry")]
    return " ".join(filter(None, fields + [s["name"] for s in job["skills"]]))[:4000]


def build_index(store):
    jobs = [j for j in catalog_jobs(store.catalog) if j["llm_processing_allowed"]]
    docs = [document(j) for j in jobs]
    vectors = embed(docs)
    with store.private.connect() as db:
        db.execute("DELETE FROM job_vectors")
        db.executemany("INSERT INTO job_vectors VALUES(?,?,?,?)",
                       [(j["source"], j["id"], digest(MODEL + doc), encode(v))
                        for j, doc, v in zip(jobs, docs, vectors, strict=True)])
    return len(jobs)


def rank(store, search, occupation):
    """Reciprocal rank fusion. None asks the caller to use ordinary SQL search."""
    with store.private.connect() as db:
        cache = {(r[0], r[1]): r for r in db.execute("SELECT * FROM job_vectors")}
    if not cache:
        return None
    literal, eligible = [], []
    for j in catalog_jobs(store.catalog):
        if occupation and (j["category"] or j["industry"] or "未标注").strip() != occupation:
            continue
        if any(folded(search) in folded(j[k] or "") for k in ("title", "company", "category")):
            literal.append(j["row_id"])
        row = cache.get((j["source"], j["id"]))
        if j["llm_processing_allowed"] and row and row[2] == digest(MODEL + document(j)):
            eligible.append((j["row_id"], row[3]))
    if not eligible:
        return None
    try:
        query = embed([search])[0]
        scores = [(sum(x*y for x, y in zip(query, unit(json.loads(v)), strict=True)), idx)
                  for idx, v in eligible]
    except (Problem, TypeError, ValueError):
        return None
    semantic = [idx for score, idx in sorted(scores, key=lambda pair: -pair[0])[:30] if score >= 0.35]
    combined = defaultdict(float)
    for group in (literal, semantic):
        for pos, idx in enumerate(group, 1):
            combined[idx] += 1 / (60 + pos)
    return sorted(combined, key=lambda idx: -combined[idx])


def install(router, store: Store):
    @router.post("/profile/embeddings/refresh")
    def refresh(owner: str = Depends(store.owner)):
        context = career_context(store, owner)
        texts = [encode(v) for v in context["experiences"]]
        if context["skills"] or any(context["profile"].values()):
            texts.insert(0, encode([context["profile"], context["skills"]]))
        if not texts:
            raise Problem(422, "unprocessable_request")
        vectors = embed(texts)
        stamp = now()
        with store.private.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if context != career_context(store, owner):
                raise Problem(409, "conflict")
            db.execute("INSERT OR REPLACE INTO profile_vectors VALUES(?,?,?)", (owner, encode(vectors), stamp))
        return dict(stored=len(vectors), model=MODEL, updatedAt=stamp)
