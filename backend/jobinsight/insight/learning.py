"""Course links come from a maintained catalog, never from generated URLs."""

import json
import re
from collections import Counter
from functools import lru_cache
from urllib.parse import quote, urlsplit
from typing import Annotated, Literal

from pydantic import Field

from jobinsight.career.market import canonical, catalog_jobs, clean_skills
from jobinsight.career.store import Payload, Problem, now, uid
from jobinsight.config import PROJECT_ROOT
from .practice import BY_KEY
from .target import SOURCE as PERSONAL, safe_label

PROVIDERS = {
    "support.google.com",
    "www.cambridgeenglish.org",
    "support.claude.com",
    "help.openai.com",
    "asq.org",
    "cn.vuejs.org",
    "cython.readthedocs.io",
    "dev.java",
    "dev.mysql.com",
    "developer.mozilla.org",
    "docs.djangoproject.com",
    "docs.docker.com",
    "docs.github.com",
    "docs.midjourney.com",
    "docs.oracle.com",
    "docs.python.org",
    "docs.ray.io",
    "dubbo.apache.org",
    "fastapi.tiangolo.com",
    "flask.palletsprojects.com",
    "git-scm.com",
    "go.dev",
    "help.figma.com",
    "help.maxon.net",
    "helpx.adobe.com",
    "itl.nist.gov",
    "jupyter.org",
    "kafka.apache.org",
    "kubernetes.io",
    "learn.microsoft.com",
    "learnenglishkids.britishcouncil.org",
    "mlflow.org",
    "mybatis.org",
    "nodejs.org",
    "numba.readthedocs.io",
    "numpy.org",
    "optuna.readthedocs.io",
    "pandas.pydata.org",
    "pytorch.org",
    "redis.io",
    "rust-lang.org",
    "spring.io",
    "sre.google",
    "support.microsoft.com",
    "ubuntu.com",
    "www.adobe.com",
    "www.aiag.org",
    "www.autodesk.com",
    "www.bilibili.com",
    "www.figma.com",
    "www.icourse163.org",
    "www.kubeflow.org",
    "www.learncpp.com",
    "www.mongodb.com",
    "www.odoo.com",
    "www.php.net",
    "www.postgresql.org",
    "www.rabbitmq.com",
    "www.teachingenglish.org.uk",
    "www.tensorflow.org",
    "www.tornadoweb.org",
    "www.typescriptlang.org",
    "zh-hans.react.dev",
}


@lru_cache(maxsize=1)
def catalog():
    rows = json.loads((PROJECT_ROOT / "config" / "learning_resources.json").read_text(encoding="utf-8"))
    for row in rows:
        parsed = urlsplit(row["url"])
        if parsed.scheme != "https" or parsed.netloc not in PROVIDERS or not row["skills"]:
            raise ValueError("Invalid local learning catalog")
    return rows


@lru_cache(maxsize=1)
def course_index():
    """Compile only the public catalog once. Never cache user input or searches."""
    by_alias = {}
    direct = []
    for index, row in enumerate(catalog()):
        direct.append({k: v for k, v in row.items() if k != "skills"})
        for alias in row["skills"]:
            by_alias.setdefault(canonical(alias), set()).add(index)
    tokens = [
        (key, re.compile(r"(?<![a-z0-9+#])" + re.escape(key) + r"(?![a-z0-9+#])"), hits)
        for key, hits in by_alias.items()
        if len(key) >= 2
    ]
    return by_alias, direct, tokens


def resources(skill: str):
    # Even a search fallback should not contain contact details or key-like strings.
    try:
        safe_label(skill)
    except ValueError:
        return []
    key = canonical(skill)
    if not key or re.search(
        r"@|(?:https?|javascript|data|file|vbscript):|(?:^|\s)sk-[a-z0-9-]{6,}|"
        r"\d{7,}|(?:password|api[-_ ]?key)[\s=:]",
        key,
    ):
        return []
    by_alias, direct, tokens = course_index()
    scores = {i: 1000 for i in by_alias.get(key, ())}
    if len(scores) < 3:
        for label, pattern, hits in tokens:
            if label != key and label in key and pattern.search(key):
                for i in hits:
                    scores[i] = max(len(label), scores.get(i, 0))
    order = sorted(scores, key=lambda i: (-scores[i], i))[:3]
    ranked = [direct[i].copy() for i in order]
    if (
        len(ranked) < 2
        and len(key) <= 60
        and not re.search(r"[@:/\\]|\d{7,}|(?:token|password|api.?key)", key)
    ):
        ranked.append(
            dict(
                title="搜索「" + skill + "」教程",
                kind="搜索",
                publisher="哔哩哔哩",
                url="https://search.bilibili.com/all?keyword=" + quote(skill + " 教程", safe=""),
            )
        )
    return ranked[:3]


def attach_links(plan):
    # Recompute on read too, so historical plans benefit from catalog corrections.
    for phase in plan["phases"]:
        for task in phase["tasks"]:
            links = resources(task["skillName"])
            task["resources"] = links
            task["resourceUrl"] = next((item["url"] for item in links if item["kind"] != "搜索"), None)
    return plan


class LibrarySearch(Payload):
    query: str = Field(default="", max_length=160)
    channel: Literal["all", "videos", "courses", "sites"] = "all"
    offset: int = Field(default=0, ge=0, le=10000)
    limit: int = Field(default=10, ge=1, le=30)


def library(search: LibrarySearch):
    """Browse only the maintained links. Never treat a search URL as a verified resource."""
    query = canonical(search.query)
    query = {"b站": "哔哩哔哩", "bilibili": "哔哩哔哩", "慕课": "mooc"}.get(query, query)
    by_alias, direct, _ = course_index()
    exact = by_alias.get(query, set())
    related = resources(search.query) if search.query else []
    recommended = {link["url"] for link in related if link["kind"] != "搜索"}
    counts = dict(all=0, videos=0, courses=0, sites=0)
    ranked = []
    for i, entry in enumerate(catalog()):
        host = urlsplit(entry["url"]).hostname
        channel = {"www.bilibili.com": "videos", "www.icourse163.org": "courses"}.get(host, "sites")
        priority = 0
        if query:
            if i in exact:
                priority = 0
            elif entry["url"] in recommended:
                priority = 1
            elif not exact and any(
                query in canonical(label) for label in (entry["title"], entry["publisher"], *entry["skills"])
            ):
                priority = 2
            else:
                continue
        counts["all"] += 1
        counts[channel] += 1
        if search.channel in ("all", channel):
            ranked.append((priority, i))
    ranked.sort()
    page = ranked[search.offset : search.offset + search.limit]
    fallback = [row for row in related if row["kind"] == "搜索"] if not counts["all"] else []
    return dict(items=[direct[i] for _, i in page], counts=counts, fallback=fallback)


class Selection(Payload):
    skills: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(min_length=1, max_length=30)


def practice(skill, job_title, soft):
    if soft:
        return (
            f"用一次{job_title}的项目复盘练习{skill}。写明当时的分歧、你采取的行动和对方反馈。",
            "一页复盘和一份同伴评议记录",
            "同伴能独立复述目标与结论，并指出一条你据此修改的内容。",
        )
    key = canonical(skill)
    if key in BY_KEY:
        task, deliverable, check = BY_KEY[key]
        return task.format(skill=skill), deliverable, check
    if key in {"numpy", "财务分析", "数据可视化"}:
        return (
            f"用{skill}整理两份示例订单表，按编号合并，单独列出重复和缺失项，再按月份汇总金额。",
            "原始样表、可重复执行的分析步骤和月度汇总表",
            "至少覆盖空值、重复编号和跨月三种情况。汇总额与去重明细之和一致。",
        )
    if key in {"kubernetes", "spring cloud", "dubbo", "微服务", "设计模式", "分布式系统"}:
        return (
            f"在最小订单查询项目中使用{skill}，处理正常请求和缺少订单两条路径，记录复现命令。",
            "项目代码、启动说明和测试结果",
            "从空目录按说明启动成功。两条路径各有一条通过的自动化测试。",
        )
    if key in {"figma", "photoshop", "illustrator", "交互设计", "视觉设计", "版式设计"}:
        return (
            f"用{skill}完成同一活动页面的桌面和手机版本，对比信息层级与留白。",
            "可编辑源文件及两版展示图",
            "两种尺寸均无文字遮挡，至少记录一处依据反馈做出的修改。",
        )
    return (
        f"从{job_title}的职责选一个具体情境，用{skill}完成一次小型练习。记录目标、输入、操作和结果。",
        "一份可检查的工作样例和操作说明",
        "说明中有明确的验收指标，复查者能按步骤复现结果并定位一个边界情况。",
    )


def suggested_practice(analysis):
    """Use verified gaps only. If those are all covered, offer a review exercise."""
    pool = set(analysis.unmatched_required_skills or analysis.matched_skills)
    steps = []
    for row in analysis.skill_statistics:
        if row.skill not in pool or row.category == "other":
            continue
        action, deliverable, check = practice(row.skill, analysis.occupation, row.category == "soft")
        steps.append(
            dict(
                skill=row.skill,
                jobs=row.job_count,
                review=row.matched,
                action=action,
                deliverable=deliverable,
                check=check,
            )
        )
        if len(steps) == 3:
            break
    return steps


def local_plan(store, owner, assessment_id, weekly_hours=6):
    assessment = store.read(owner, "assessment", assessment_id)[0]
    job = assessment["targetJob"]
    pool = [j for j in catalog_jobs(store.catalog) if j["category"] == job["category"] and j["skills"]]
    personal = job["source"] == PERSONAL
    if personal and not job["category"]:
        pool = []
    if not personal and not any((j["source"], j["id"]) == (job["source"], job["id"]) for j in pool):
        raise Problem(409, "conflict")
    frequency = Counter(s["canonicalKey"] for posting in pool for s in posting["skills"])
    kinds = {s["canonicalKey"]: s["type"] for s in job["skills"]}
    focus = assessment["missingSkills"] or assessment["matchedSkills"]
    if not focus:
        raise Problem(422, "unprocessable_request")
    order = {canonical(skill): i for i, skill in enumerate(assessment.get("prioritySkills", []))}
    ranked = sorted(
        clean_skills(focus),
        key=lambda s: (
            order.get(canonical(s), len(order)),
            kinds.get(canonical(s)) != "professional",
            -frequency[canonical(s)],
            s.casefold(),
        ),
    )
    tasks = []
    for index, skill in enumerate(ranked[:6], 1):
        key = canonical(skill)
        action, deliverable, check = practice(skill, job["title"], kinds.get(key) == "soft")
        tasks.append(
            dict(
                id=uid(),
                title=f"{skill} · 岗位练习",
                description=action,
                skillName=skill,
                priority="HIGH" if key in order or index < 3 else "MEDIUM",
                estimatedHours=2 if index < 3 else 3,
                recommendationBasis=("你选择了优先练习。" if key in order else "")
                + (
                    f"该技能出现在同领域 {frequency[key]} / {len(pool)} 个可评估岗位中。"
                    if pool
                    else "来自你核对过的自定义岗位要求。"
                ),
                deliverable=deliverable,
                acceptanceCriteria=check,
                status="NOT_STARTED",
                sortOrder=index,
                resourceUrl=None,
            )
        )
    phases = []
    for task in tasks:
        if (
            not phases
            or sum(t["estimatedHours"] for t in phases[-1]["tasks"]) + task["estimatedHours"] > weekly_hours
        ):
            phases.append(
                dict(id=uid(), title=f"第 {len(phases) + 1} 周", sortOrder=len(phases) + 1, tasks=[])
            )
        phases[-1]["tasks"].append(task)
    for phase in phases:
        hours = sum(t["estimatedHours"] for t in phase["tasks"])
        phase["description"] = f"本周预计 {hours} 小时。完成每项练习后对照验收标准检查并记录进度。"
    purpose = "未匹配技能" if assessment["missingSkills"] else "已匹配技能的巩固"
    return attach_links(
        dict(
            id=uid(),
            assessmentId=assessment_id,
            revisionNumber=0,
            targetJob={k: job[k] for k in ("id", "title", "company")},
            localOnly=personal,
            title=job["title"] + "学习计划",
            summary=f"根据{purpose}安排 {len(tasks)} 项练习，预计 {sum(t['estimatedHours'] for t in tasks)} 小时。",
            recommendationBasis=(
                ("先按你的勾选顺序安排练习，其余优先专业技能，" if order else "优先专业技能，")
                + ("同类按出现岗位数排序，" if pool else "")
                + f"最多选六项。按每周 {weekly_hours} 小时安排本地练习。"
            ),
            generationSource="LOCAL",
            generatedAt=now(),
            phases=phases,
            status="ACTIVE",
            progress=dict(completedTasks=0, totalTasks=len(tasks), percent=0),
        )
    )
