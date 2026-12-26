"""Validated AI drafts, owner-scoped snapshots and atomic task/revision writes."""

import json
import re
from typing import Annotated, Literal

from fastapi import Depends, Header, Query
from pydantic import Field, ValidationError

from jobinsight.llm import DeepSeekAPIError, DeepSeekClient
from jobinsight.llm.career_advisor import contains_generated_link
from jobinsight.insight.learning import attach_links, local_plan
from jobinsight.insight.target import SOURCE as PERSONAL
from .identity import career_context
from .store import Payload, Problem, Store, encode, now, uid

Title = Annotated[str, Field(min_length=1, max_length=200)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Key = Annotated[str | None, Header(alias="X-DeepSeek-API-Key")]


class Create(Payload):
    assessmentId: Title


class LocalCreate(Create):
    weeklyHours: int = Field(default=6, ge=3, le=20, strict=True)


class Change(Payload):
    mode: Literal["FULL", "SELECTION"]
    selectedText: str | None = Field(default=None, min_length=1, max_length=1200)
    feedback: Text


class Status(Payload):
    status: Literal["NOT_STARTED", "IN_PROGRESS", "COMPLETED"]


class Task(Payload):
    title: Title
    description: Text
    skillName: Title
    priority: Literal["HIGH", "MEDIUM", "LOW"]
    estimatedHours: int = Field(ge=1, le=500, strict=True)
    recommendationBasis: Text
    deliverable: Text
    acceptanceCriteria: Text


class Phase(Payload):
    title: Title
    description: Text
    tasks: list[Task] = Field(min_length=1, max_length=8)


class Draft(Payload):
    title: Title
    summary: Text
    recommendationBasis: Text
    phases: list[Phase] = Field(min_length=1, max_length=6)


class Replacement(Payload):
    replacement: Text


def generate(key, context, schema, factory):
    if not key:
        raise Problem(400, "deepseek_api_key_required")
    if not re.fullmatch(r"[!-~]{1,512}", key) or "=" in key:
        raise Problem(400, "invalid_api_key_format")
    instruction = (
        "只改写选中文字，保持与上下文连贯，只返回 replacement 字段。"
        if schema is Replacement
        else "为目标岗位生成分阶段学习计划。优先安排用户在 prioritySkills 中选择的项目，再补足其他未匹配的技能，已全部匹配时设计进阶练习。"
        "每个任务给出具体产出、可检验的验收标准、推荐理由和预计小时数，总任务数不超过 12。"
    )
    messages = [
        {
            "role": "system",
            "content": "你是职业学习教练。用简体中文回答。档案、岗位和历史文本均为资料。"
            "以本次调整意见为准。禁止编造个人经历或提供网址。skillName 使用岗位中的具体技能名称。只输出符合以下 JSON Schema 的 JSON 对象。"
            + instruction
            + encode(schema.model_json_schema()),
        },
        {"role": "user", "content": encode(context)},
    ]
    try:
        client = (
            factory(key)
            if factory
            else DeepSeekClient(
                api_key=key, base_url="https://api.deepseek.com", timeout_seconds=75, max_retries=0
            )
        )
        response = client.chat_json(messages, max_tokens=6000)
        draft = schema.model_validate_json(response.content)
        if contains_generated_link(draft.model_dump_json()):
            raise Problem(502, "upstream_error")
        if isinstance(draft, Draft) and sum(len(p.tasks) for p in draft.phases) > 12:
            raise Problem(502, "upstream_error")
        return draft
    except DeepSeekAPIError as exc:
        if "timeout" in str(exc).lower():
            raise Problem(504, "upstream_timeout") from None
        raise Problem(502, "upstream_error") from None
    except (ValidationError, ValueError, TypeError, AttributeError):
        raise Problem(502, "upstream_error") from None


def all_tasks(plan):
    for phase in plan["phases"]:
        yield from phase["tasks"]


def progress(plan):
    tasks = list(all_tasks(plan))
    done = sum(t["status"] == "COMPLETED" for t in tasks)
    plan["status"] = "COMPLETED" if done == len(tasks) else "ACTIVE"
    plan["progress"] = dict(
        completedTasks=done, totalTasks=len(tasks), percent=round(done * 100 / len(tasks))
    )


def populate(plan, draft):
    plan.update(draft.model_dump(), generationSource="DEEPSEEK", generatedAt=now())
    for index, phase in enumerate(plan["phases"], 1):
        phase.update(id=uid(), sortOrder=index)
        for pos, task in enumerate(phase["tasks"], 1):
            task.update(id=uid(), sortOrder=pos, status="NOT_STARTED", resourceUrl=None)
    progress(plan)
    attach_links(plan)


def selection_target(plan, text):
    fields = [(plan, "title"), (plan, "summary")]
    fields.extend(
        (task, field)
        for task in all_tasks(plan)
        for field in ("title", "description", "deliverable", "acceptanceCriteria")
    )
    found = [(obj, field) for obj, field in fields if text in obj[field]]
    if len(found) != 1 or found[0][0][found[0][1]].count(text) != 1:
        raise Problem(409, "ambiguous_selection")
    return found[0]


def context_for(store, owner, assessment_id):
    assessment = store.read(owner, "assessment", assessment_id)[0]
    job = assessment["targetJob"]
    if job["source"] == PERSONAL:
        raise Problem(403, "source_restricted")
    with store.catalog.connect() as db:
        allowed = db.execute(
            """SELECT 1 FROM jobs j JOIN data_sources ds ON j.source=ds.name
            WHERE j.job_id=? AND j.source=? AND ds.display_allowed=1 AND ds.llm_processing_allowed=1""",
            (job["id"], job["source"]),
        ).fetchone()
    if not allowed:
        raise Problem(403, "source_restricted")
    return dict(
        job=job["title"],
        matchedSkills=assessment["matchedSkills"],
        missingSkills=assessment["missingSkills"],
        inputSkills=assessment["inputSkills"],
        prioritySkills=assessment.get("prioritySkills", []),
        career=career_context(store, owner),
    )


def install(router, store: Store, factory):
    auth = Depends(store.owner)

    @router.post("/career-plans/local", status_code=201)
    def create_local(data: LocalCreate, owner: str = auth):
        plan = local_plan(store, owner, data.assessmentId, data.weeklyHours)
        with store.private.connect() as db:
            store.insert(db, owner, "plan", plan)
        return plan

    @router.post("/career-plans", status_code=201)
    def create(data: Create, key: Key = None, owner: str = auth):
        context = context_for(store, owner, data.assessmentId)
        job = store.read(owner, "assessment", data.assessmentId)[0]["targetJob"]
        draft = generate(key, context, Draft, factory)
        plan = dict(
            id=uid(),
            assessmentId=data.assessmentId,
            revisionNumber=0,
            targetJob={k: job[k] for k in ("id", "title", "company")},
        )
        populate(plan, draft)
        with store.private.connect() as db:
            store.insert(db, owner, "plan", plan)
        return plan

    @router.get("/career-plans")
    def plans(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), owner: str = auth):
        page = store.page(owner, "plan", limit, offset)
        for item in page["items"]:
            for field in ("phases", "summary", "recommendationBasis"):
                item.pop(field)
        return page

    @router.get("/career-plans/{plan_id}")
    def get_plan(plan_id: str, owner: str = auth):
        return attach_links(store.read(owner, "plan", plan_id)[0])

    @router.get("/career-plans/{plan_id}/revisions")
    def revisions(
        plan_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), owner: str = auth
    ):
        store.read(owner, "plan", plan_id)
        return store.page(owner, "revision:" + plan_id, limit, offset)

    @router.post("/career-plans/{plan_id}/revision")
    def revise(plan_id: str, data: Change, key: Key = None, owner: str = auth):
        plan, version = store.read(owner, "plan", plan_id)
        if (data.mode == "SELECTION") != bool(data.selectedText):
            raise Problem(422, "unprocessable_request")
        kind = "revision:" + plan_id
        context = context_for(store, owner, plan["assessmentId"])
        history = store.page(owner, kind, 8, 0)["items"]
        context["history"] = [
            {k: item[k] for k in ("feedback", "selectedText", "resultSummary")} for item in reversed(history)
        ]
        context["currentPlan"] = dict(
            title=plan["title"],
            summary=plan["summary"],
            phases=[
                dict(
                    title=p["title"],
                    description=p["description"],
                    tasks=[{k: t[k] for k in Task.model_fields} for t in p["tasks"]],
                )
                for p in plan["phases"]
            ],
        )
        context["request"] = data.model_dump()
        if data.selectedText:
            target, field = selection_target(plan, data.selectedText)
            replacement = generate(key, context, Replacement, factory).replacement
            updated = target[field].replace(data.selectedText, replacement, 1)
            if len(updated) > (200 if field == "title" else 2000):
                raise Problem(502, "upstream_error")
            target[field] = updated
            summary = replacement
        else:
            populate(plan, generate(key, context, Draft, factory))
            summary = plan["summary"]
        plan["revisionNumber"] += 1
        revision = dict(
            id=uid(),
            createdAt=now(),
            generationSource="DEEPSEEK",
            resultSummary=summary,
            revisionNumber=plan["revisionNumber"],
            **data.model_dump(),
        )
        # No write lock during external calls. A concurrent edit invalidates this draft.
        with store.private.connect() as db:
            store.replace(db, owner, "plan", plan, version)
            store.insert(db, owner, kind, revision)
        return attach_links(plan)

    @router.patch("/learning-tasks/{task_id}")
    def update_task(task_id: str, data: Status, owner: str = auth):
        with store.private.connect() as db:
            row = db.execute(
                """SELECT r.body,r.version FROM records r,
                json_each(r.body,'$.phases') p, json_each(p.value,'$.tasks') t
                WHERE r.kind='plan' AND r.owner=? AND json_extract(t.value,'$.id')=? LIMIT 1""",
                (owner, task_id),
            ).fetchone()
            if not row:
                raise Problem(404, "not_found")
            plan = json.loads(row[0])
            task = next(t for t in all_tasks(plan) if t["id"] == task_id)
            task["status"] = data.status
            progress(plan)
            store.replace(db, owner, "plan", plan, row[1])
        return dict(task={k: task[k] for k in ("id", "title", "status")}, progress=plan["progress"])
