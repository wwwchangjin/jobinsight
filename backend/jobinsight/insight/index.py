"""Offline sparse-vector knowledge base with BM25 and cosine retrieval."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import math
import re
import threading

from jobinsight.career.market import canonical, folded
from jobinsight.career.store import digest, encode

VERSION = "zh-bigram-tfidf-v1"
WORD = re.compile(r"[a-z0-9][a-z0-9_+#./-]*|[\u3400-\u9fff]+")
COMMON = {
    "哪些",
    "岗位",
    "要求",
    "技能",
    "适合",
    "工作",
    "需要",
    "什么",
    "招聘",
    "能力",
    "职位",
    "有没有",
    "比较",
    "可以",
    "如何",
    "情况",
    "专业",
    "经验",
    "公司",
    "待遇",
    "学历",
}


def terms(text):
    for part in WORD.findall(folded(text)):
        if part[0].isascii():
            value = canonical(part.rstrip(".-/"))
            if value and not value.isnumeric():
                yield value
        else:
            # Bigrams work without a segmentation model or external download.
            for i in range(len(part) - 1):
                if part[i : i + 2] not in COMMON:
                    yield part[i : i + 2]


def document(job):
    fields = [
        job["title"],
        job["title"],
        job["category"],
        job["city"],
        job["industry"],
        job["company"],
        job["education"],
        job["experience"]["label"],
    ]
    skills = [s["name"] for s in job["skills"]]
    return " ".join(filter(None, [*fields, *skills, *skills, job["description"][:12000]]))


def vector(counts, idf):
    raw = {term: (1 + math.log(count)) * idf[term] for term, count in counts.items() if term in idf}
    norm = math.sqrt(sum(v * v for v in raw.values())) or 1
    return {key: value / norm for key, value in raw.items()}


@dataclass
class Index:
    signature: str
    counts: list
    weights: list
    idf: dict
    postings: dict
    lengths: list
    mean: float

    def scores(self, question, allowed):
        tokens = Counter(digest(term) for term in terms(question))
        query = vector(tokens, self.idf)
        bm, cos = defaultdict(float), defaultdict(float)
        for term, w in query.items():
            postings = self.postings[term]
            idf = math.log(1 + (len(self.counts) - len(postings) + 0.5) / (len(postings) + 0.5))
            for i in postings:
                if i not in allowed:
                    continue
                freq = self.counts[i][term]
                bm[i] += idf * 2.2 * freq / (freq + 1.2 * (0.25 + 0.75 * self.lengths[i] / self.mean))
                cos[i] += w * self.weights[i][term]
        fused = defaultdict(float)
        for scores in (bm, cos):
            for rank, i in enumerate(sorted(scores, key=lambda i: (-scores[i], i)), 1):
                fused[i] += 1 / (60 + rank)
        return bm, cos, fused

    def rank(self, question, allowed):
        bm, cos, fused = self.scores(question, allowed)
        # Retain all documents passing explicit structured filters, even
        # when a numeric question has no relevant lexical terms.
        order = sorted(allowed, key=lambda i: (-fused[i], i))
        return order, {
            i: dict(bm25=round(bm[i], 3), cosine=round(cos[i], 4), rrf=round(fused[i], 6)) for i in order
        }


def assemble(signature, counts):
    postings = defaultdict(list)
    for i, row in enumerate(counts):
        for term in row:
            postings[term].append(i)
    idf = {term: math.log((len(counts) + 1) / (1 + len(rows))) + 1 for term, rows in postings.items()}
    lengths = [sum(row.values()) for row in counts]
    return Index(
        signature,
        counts,
        [vector(c, idf) for c in counts],
        idf,
        postings,
        lengths,
        (sum(lengths) / max(1, len(lengths))) or 1,
    )


class Knowledge:
    """Rebuild changed rows only. The index stores no questions, resumes or cleartext JD."""

    def __init__(self, private):
        self.private = private
        self.lock = threading.Lock()
        self.active = None

    def snapshot(self, jobs):
        docs = [document(j) for j in jobs]
        ids = [(j["source"], j["id"], digest(VERSION + doc)) for j, doc in zip(jobs, docs)]
        signature = digest(encode(ids))
        with self.lock:
            if self.active and self.active.signature == signature:
                return self.active
            with self.private.connect() as db:
                db.execute("""CREATE TABLE IF NOT EXISTS local_vectors(
                    source TEXT NOT NULL, job TEXT NOT NULL, version TEXT NOT NULL,
                    frequencies TEXT NOT NULL, PRIMARY KEY(source,job))""")
                cache = {(r[0], r[1]): (r[2], r[3]) for r in db.execute("SELECT * FROM local_vectors")}
                counts, changed = [], []
                for (source, jid, version), text in zip(ids, docs):
                    previous = cache.pop((source, jid), None)
                    if previous and previous[0] == version:
                        counts.append(json.loads(previous[1]))
                    else:
                        row = Counter(digest(term) for term in terms(text))
                        counts.append(row)
                        changed.append((source, jid, version, encode(row)))
                if changed:
                    db.executemany("INSERT OR REPLACE INTO local_vectors VALUES(?,?,?,?)", changed)
                if cache:
                    db.executemany("DELETE FROM local_vectors WHERE source=? AND job=?", cache.keys())
            self.active = assemble(signature, counts)
            return self.active
