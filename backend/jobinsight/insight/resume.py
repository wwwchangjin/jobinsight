"""Local resume intake. Raw resumes never enter a project database or LLM call."""

import json
import os
from functools import lru_cache
from pathlib import Path
import re
import subprocess
import sys
import threading
from typing import Annotated, Literal
import unicodedata

from pydantic import AfterValidator, Field

from jobinsight.career.market import clean_skills, coverage_percent, skill_weight
from jobinsight.skill_keys import ALIASES, canonical
from jobinsight.career.store import Payload, Problem
from jobinsight.config import PROJECT_ROOT

from .evidence import card, excerpt, redact
from .learning import resources
from .target import PersonalTarget, SOFT, safe_label
from .resume_reader import FORMATS, MAX_BYTES, MAX_TEXT

DEGREES = ("高中", "中专", "大专", "本科", "硕士", "博士")
LEVELS = {name: level for name, level in zip(DEGREES, (1, 1, 2, 3, 4, 5))}
LIMIT = threading.BoundedSemaphore(2)

Skill = Annotated[str, Field(min_length=1, max_length=160), AfterValidator(safe_label)]


class Candidate(Payload):
    skills: list[Skill] = Field(max_length=200)
    education: Literal["高中", "中专", "大专", "本科", "硕士", "博士"] | None = None
    years: float | None = Field(default=None, ge=0, le=60, allow_inf_nan=False)
    graduate: bool | None = None


class MatchRequest(Candidate):
    occupation: str | None = Field(default=None, max_length=100)
    jobId: str | None = Field(default=None, max_length=512)
    source: str | None = Field(default=None, max_length=120)
    personal: PersonalTarget | None = None


def read_document(data, kind):
    if len(data) > MAX_BYTES:
        raise Problem(413, "file_too_large")
    if kind not in FORMATS:
        raise Problem(415, "unsupported_format")
    if not data:
        raise Problem(422, "empty_resume")
    script = Path(__file__).with_name("resume_reader.py")
    # Keep server credentials and the user's profile directory out of the worker.
    allowed = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "PYTHONPATH", "LANG", "SYSTEMDRIVE")
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    try:
        result = subprocess.run(
            [sys.executable, str(script), kind],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=50,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise Problem(408, "parse_timeout") from None
    except (ValueError, OSError):
        raise Problem(422, "invalid_document") from None
    if "error" in out:
        raise Problem(422, out["error"])
    if not out.get("text") or len(out["text"]) > MAX_TEXT:
        raise Problem(422, "invalid_document")
    return out


EXTRA = {
    "C++": [],
    "C#": [],
    "C": ["C语言", "C 语言"],
    "Go": ["Golang"],
    "Python": ["Python3", "Python 3"],
    "Vue": ["Vue3", "Vue 3", "Vue2"],
    "Java": ["Java8", "Java17", "Java 8", "Java 17"],
    "TypeScript": [],
    "Node.js": [],
    "PostgreSQL": ["Postgres"],
    "Kubernetes": ["K8s"],
    "Spring Boot": ["SpringBoot"],
    "Power BI": ["PowerBI"],
    "团队协作": ["团队合作"],
    "电话销售": [],
    "微信营销": [],
    "沟通能力": ["沟通协调能力"],
    "Git": [],
    "NumPy": [],
    "Pandas": [],
    "React": ["React.js"],
    "数据分析": [],
    "机器学习": [],
    "数据可视化": [],
    "深度学习": [],
    "数据挖掘": [],
    "PyTorch": [],
    "TensorFlow": [],
    "HTML": ["HTML5"],
    "CSS": ["CSS3"],
    "Excel": [],
    "Word": [],
    "PowerPoint": ["PPT"],
    "Linux": [],
    "Figma": [],
    "Photoshop": [],
    "MySQL": ["MySQL8"],
    "项目管理": [],
    "Kafka": [],
    "Jupyter": ["Jupyter Notebook"],
    "MongoDB": [],
    "RabbitMQ": [],
    "MyBatis": [],
    "Dubbo": [],
    "Spring Cloud": ["SpringCloud"],
    "JVM": [],
    "Rust": [],
    "CMake": [],
    "GitHub Actions": [],
    "Elasticsearch": [],
    "Hadoop": [],
    "Spark": [],
    "Scikit-learn": ["sklearn"],
    "Tableau": [],
    "MATLAB": [],
    "OpenCV": [],
    "Shell": [],
    "Bash": [],
    "AutoCAD": [],
    "SolidWorks": [],
    "Blender": [],
    "Premiere Pro": [],
    "After Effects": [],
    "UI 设计": [],
    "客户关系管理": ["CRM"],
    "财务分析": [],
    "供应链管理": [],
    "库存管理": [],
    "质量管理": [],
    "英语教学": [],
    "课堂管理": [],
    "会计核算": [],
}

NEGATIVE = re.compile(
    r"正在(?:自学|学习)|在学|备考|未来打算|自学中|学习中|想学|打算学|准备学|计划学|待学|暂未学|未学过|"
    r"还?不(?:太|怎么)?会|尚?未(?:曾|有|能)?(?:学习|使用|接触|掌握|了解|熟悉|做过)|不(?:熟悉|懂|掌握|了解|擅长|会用)|"
    r"没有(?:任何)?(?:使用|接触|学过|掌握|做过)?|缺乏|欠缺|零基础|待(?:学|提升|掌握)|"
    r"(?:准备|预计|打算|计划|希望|想要?|拟|需要|将要)(?:去)?(?:自学|学习|掌握|了解|接触|补充|提升|熟悉)|"
    r"学习计划|未来计划|目标技能|岗位要求|任职要求|职位描述|技能缺口|"
    r"\b(?:no experience (?:with|in)|not (?:yet )?(?:familiar|proficient|experienced)|plan to learn|want to learn|currently learning|learning goals|never used|to learn)\b",
    re.I,
)
POSITIVE = re.compile(
    r"熟练|精通|熟悉|掌握|使用|负责|基于|擅长|了解|运用|用过|已学|具备|\b(?:used|proficient|familiar)\b", re.I
)


@lru_cache(maxsize=8)
def _build_lexicon(pairs):
    names, lookup = {}, {}
    for key, name in pairs:
        names.setdefault(key, name)
    aliases = json.loads((PROJECT_ROOT / "config/skill_normalization.json").read_text(encoding="utf-8"))[
        "aliases"
    ]
    for name in [*aliases.values(), *EXTRA, *sorted(SOFT)]:
        names[canonical(name)] = name
    for key, name in names.items():
        lookup[canonical(name)] = key
        lookup[name.casefold()] = key
    for name, variants in EXTRA.items():
        for alias in variants:
            lookup[alias.casefold()] = canonical(name)
    for alias, name in {**ALIASES, **aliases}.items():
        if canonical(name) in names:
            lookup[alias.casefold()] = canonical(name)
    # Exclude noise, implausible dictionary entries and lone Latin letters.
    ignored = {"学习", "工作", "办公", "能力", "项目", "技能", "经验", "专业", "负责", "简历", "大学", "研究"}
    tokens = [
        word
        for word in lookup
        if 1 < len(word) <= 55 and word not in ignored and not re.search(r"[@:;\n]|^\d+$", word)
    ]
    rules = [r"(?-i:(?<![a-zA-Z0-9_])C(?![+a-zA-Z0-9_#]|\s*语言))"]
    for word in sorted(tokens, key=lambda w: (-len(w), w)):
        start = r"(?<![a-z0-9_+#])" if word[0].isascii() else ""
        end = r"(?![a-z0-9_+#])" if word[-1].isascii() else ""
        rules.append(start + re.escape(word).replace(r"\ ", r"\s*") + end)
    return names, lookup, re.compile("|".join(rules), re.I | re.ASCII)


def lexicon(jobs):
    pairs, seen = [], set()
    for job in jobs:
        for skill in job["skills"]:
            key = skill["canonicalKey"]
            if key not in seen:
                seen.add(key)
                pairs.append((key, skill["name"]))
    names, lookup, pattern = _build_lexicon(tuple(pairs))
    return dict(names), dict(lookup), pattern


def experience_hint(text):
    # Only count explicit totals, never calendar years, project dates or a JD minimum.
    years = re.search(
        r"(?:工作经验|工作年限|从业年限|工龄|累计工作|从业)\s*[:：]?\s*(\d{1,2}(?:\.\d)?)\s*年|"
        r"(?<![\d.])(\d{1,2}(?:\.\d)?)\s*年(?:以上)?(?:全职|相关|行业|实际|开发)?(?:工作|从业|开发)经验",
        text,
    )
    if years:
        amount = float(years[1] or years[2])
        if amount <= 60:
            return amount
    english = re.search(
        r"(?<![\d.])(\d{1,2}(?:\.\d)?)\+?\s*years?['’]?\s+(?:of\s+)?(?:work\s+|professional\s+)?experience\b",
        text,
        re.I,
    )
    if english and float(english[1]) <= 60:
        return float(english[1])
    chinese = re.search(r"([一二两三四五六七八九十])年(?:全职|相关)?(?:工作|从业|开发)经验", text)
    if chinese and (not chinese.start() or text[chinese.start() - 1] not in "一二两三四五六七八九十"):
        return float("一二三四五六七八九十".index(chinese[1].replace("两", "二")) + 1)
    return None


ACTION = re.compile(
    r"构建|搭建|实现|清理|清洗|整理|处理了?|编写|编排|重构|部署|优化|压缩|迁移|交付|修复|落地|调试|上线|"
    r"维护|改造|推动|带领|解决|协调|策划|完成|制作|承接|绘制|复盘|改进|设计了|开发了|独立(?:开发|设计)|"
    r"(?:(?:使用|运用|基于|利用|采用|通过).{1,30}(?:开发|设计|分析|验证|统计|管理|测试|训练|协作))|"
    r"\b(?:built|implemented|developed|deployed|optimized|processed|delivered|designed|improved|reduced|tested)\b",
    re.I,
)
QUANTITY = re.compile(
    r"(?<![A-Za-z_])\d+(?:\.\d+)?\s*(?:%|倍|(?:百|千|万|亿)?(?:条|份|人次|次|行|笔|个|页|件|单|台|家|名|例|款|元)|"
    r"小时|分钟|毫秒|秒|(?:ms|gb|mb|tb|qps|rows|records|users|requests|hours|minutes|seconds)\b)",
    re.I,
)


def mark_evidence(found, keys, clauses, index):
    # Co-occurrence is a writing cue, never an assertion of mastery or an extra scoring factor.
    if not keys:
        return
    sentence = "，".join(clauses)
    if not ACTION.search(sentence):
        return
    level = "quantified" if QUANTITY.search(sentence) else "action"
    for key in keys:
        item = found[key]
        if item["evidence"] == "listed" or (level == "quantified" and item["evidence"] == "action"):
            item.update(evidence=level, evidenceLine=index)


def extract(document, jobs):
    names, lookup, pattern = lexicon(jobs)
    compact = {key.replace(" ", ""): value for key, value in lookup.items()}
    text = unicodedata.normalize("NFKC", document["text"])
    found, skipped, degrees, lines = {}, set(), [], []
    ignore_section = False
    for index, raw in enumerate(text.splitlines(), 1):
        line = redact(raw).strip()
        heading = line.strip("•-*#【】[]、· :")
        if re.fullmatch(
            r"学习计划|计划学习|希望掌握|待学习技能|准备学习|未来计划|职业目标|求职意向|任职要求|岗位要求|招聘要求|职位描述|目标技能|learning goals|job requirements",
            heading,
            re.I,
        ):
            ignore_section = True
            continue
        # Do not interpret a skill in a URL, contact line or copied job requirements.
        if not line or re.match(
            r"^(?:姓名|联系方式|电话|手机|邮箱|微信|地址|出生|求职意向|目标岗位|求职目标|期望职位|岗位要求|任职要求|职位描述)\s*[:：]",
            line,
        ):
            continue
        if re.match(
            r"^(?:专业技能|掌握技能|技能清单|教育背景|工作经历|工作经验|项目经历|项目经验|实习经历|个人优势|个人技能|技能特长|获奖情况|证书|技术栈|个人简介|职业经历|skills|projects|education|experience)",
            heading,
            re.I,
        ) or POSITIVE.match(heading):
            ignore_section = False
        for sentence in re.split(
            r"[;。!?！？；]|\.\s+|但是|但我|但(?=不|会|还|未|已|暂|掌握|熟悉)|然而|不过|\bbut\b",
            line,
            flags=re.I,
        ):
            keys, clauses = set(), []
            negative = ignore_section
            for part in re.split(r"[,，]", sentence):
                if not part:
                    continue
                if ignore_section or NEGATIVE.search(part):
                    negative = True
                elif POSITIVE.search(part):
                    negative = False
                if not negative:
                    lines.append(part)
                    clauses.append(part)
                    for phrase, degree in (
                        (r"\bbachelor(?:['’]s)?\b|\bb\.sc\.?", "本科"),
                        (r"\bmaster(?:['’]s)?\s+(?:degree|of)\b|\bm\.sc\.?", "硕士"),
                        (r"\bph\.?d\b|\bdoctorate\b", "博士"),
                    ):
                        if re.search(phrase, part, re.I):
                            degrees.append(degree)
                    for degree in re.findall(r"博士|硕士|本科|学士|大专|专科|中专|高中", part):
                        degrees.append({"学士": "本科", "专科": "大专"}.get(degree, degree))
                for match in pattern.finditer(part):
                    term = match[0].casefold()
                    key = lookup.get(term) or compact.get(re.sub(r"\s", "", term))
                    if not key or (
                        term == "go" and match[0] == "go" and re.search(r"\b(?:to|for|on)\b", part, re.I)
                    ):
                        continue
                    if negative or re.match(
                        r"\s*(?:尚未|未掌握|不会|不熟悉|零基础|待学习|学习中|正在学习|还不会|不太会)",
                        part[match.end() :],
                    ):
                        skipped.add(key)
                        continue
                    # Keep only dictionary labels and line references. No resume excerpt leaves here.
                    found.setdefault(
                        key,
                        dict(
                            name=names[key],
                            key=key,
                            line=index,
                            mentions=0,
                            evidence="listed",
                            evidenceLine=index,
                        ),
                    )
                    found[key]["mentions"] += 1
                    keys.add(key)
            mark_evidence(found, keys, clauses, index)
    years = experience_hint("\n".join(lines))
    degree = max(degrees, key=LEVELS.get, default=None)
    return dict(
        format=document["format"],
        pages=document["pages"],
        ocrPages=document["ocrPages"],
        characters=len(text.strip()),
        education=degree,
        years=years,
        graduate=True if re.search(r"在校生|应届(?:生|毕业生)", "".join(lines)) else None,
        skills=list(found.values())[:200],
        excluded=[names[key] for key in sorted(skipped - found.keys())][:20],
        truncated=len(found) > 200,
    )


def criteria(job, data):
    degree = job["education"]
    exp = job["experience"]
    if job["educationConflict"]:
        education = "review"
    elif degree == "学历不限":
        education = "open"
    elif degree not in LEVELS or data.education is None:
        education = "unknown"
    else:
        education = "met" if LEVELS[data.education] >= LEVELS[degree] else "below"
    if exp["conflict"]:
        years = "review"
    elif exp["label"] == "经验不限":
        years = "open"
    elif exp["label"] == "在校 / 应届":
        years = "unknown" if data.graduate is None else ("met" if data.graduate else "review")
    elif data.years is None or (exp["minimum"] is None and exp["maximum"] is None):
        years = "unknown"
    elif exp["minimum"] is not None and data.years < exp["minimum"]:
        years = "below"
    elif exp["maximum"] is not None and data.years > exp["maximum"]:
        years = "review"
    else:
        years = "met"
    return dict(education=education, experience=years)


def compare(job, data, known):
    matched, gaps = [], []
    total = score = 0
    for item in job["skills"]:
        weight = skill_weight(item)
        total += weight
        evidence = dict(name=item["name"], key=item["canonicalKey"], type=item["type"], weight=weight)
        if item["canonicalKey"] in known:
            matched.append(evidence)
            score += weight
        else:
            gaps.append(evidence)
    return dict(
        job=card(job),
        score=coverage_percent(score, total),
        earned=score,
        possible=total,
        matched=matched,
        gaps=gaps,
        checks=criteria(job, data),
        sparse=len(job["skills"]) < 3,
    )


def match(jobs, data):
    known = {canonical(s) for s in clean_skills(data.skills)}
    if not known:
        raise Problem(422, "unprocessable_request")
    if data.personal:
        if data.jobId or data.source or data.occupation:
            raise Problem(422, "invalid_target")
        pool = [data.personal.job()]
    else:
        pool = [j for j in jobs if not data.occupation or j["category"] == data.occupation]
    items = [compare(job, data, known) for job in pool if job["skills"]]
    # Sort by explicit coverage, then evidence volume. Do not rank by education or years.
    items.sort(key=lambda item: (-item["score"], -item["earned"], item["job"]["title"], item["job"]["id"]))
    targets = [
        r
        for r in items
        if data.jobId
        and r["job"]["id"] == data.jobId
        and (not data.source or r["job"]["source"] == data.source)
    ]
    if data.jobId and not targets:
        raise Problem(404, "no_evidence")
    if len(targets) > 1:
        raise Problem(409, "conflict")
    selected = targets[0] if targets else next(iter(items), None)
    if selected:
        job = next(
            j for j in pool if (j["id"], j["source"]) == (selected["job"]["id"], selected["job"]["source"])
        )
        selected = {**selected, "rank": items.index(selected) + 1}
        for item in selected["matched"] + selected["gaps"]:
            skill = next(s for s in job["skills"] if s["canonicalKey"] == item["key"])
            term = skill.get("mention", item["name"])
            item["quote"] = (
                excerpt(job["description"], [term], 95)
                if term.casefold() in job["description"].casefold()
                else ""
            )
        peers = [
            j
            for j in jobs
            if (job["category"] is not None or not data.personal)
            and j["category"] == job["category"]
            and j["skills"]
        ]
        # A peer may benefit from multiple skills but is counted only once by the simulator.
        # Keep only gaps relevant to this target plus the total number of missing keys.
        gap_keys = {s["key"] for s in selected["gaps"]}
        selected["peerGaps"] = []
        for peer in peers:
            missing = {s["canonicalKey"] for s in peer["skills"]} - known
            selected["peerGaps"].append(dict(missing=len(missing), keys=sorted(missing & gap_keys)))
        for item in selected["gaps"]:
            item["resources"] = resources(item["name"])
            item["projected"] = coverage_percent(selected["earned"] + item["weight"], selected["possible"])
            item["peers"] = sum(any(s["canonicalKey"] == item["key"] for s in j["skills"]) for j in peers)
            item["peerTotal"] = len(peers)
        selected["gaps"].sort(key=lambda item: (-item["weight"], -item["peers"], item["key"]))
        selected.update(
            listedEducation=job["listedEducation"],
            jdEducation=job["jdEducation"],
            quote=excerpt(job["description"], [s["name"] for s in job["skills"]], 230),
        )
    ranking = [
        dict(
            job=i["job"],
            score=i["score"],
            sparse=i["sparse"],
            matched=len(i["matched"]),
            total=len(i["matched"]) + len(i["gaps"]),
        )
        for i in items
    ]
    return dict(
        selected=selected,
        total=len(pool),
        assessable=len(items),
        ranking=ranking,
        withMatch=sum(bool(i["matched"]) for i in items),
        algorithm="weighted-skill-coverage-v1",
    )
