"""Only transmit task-specific inputs. No resumes, listings, account data or system prompts."""

import json
from pathlib import Path

from js import jobInsightAI, jobInsightFeed
from jobinsight.db import Database
from jobinsight.insight import agent, learning
from jobinsight.insight.evidence import redact
from jobinsight.llm.career_advisor import CareerAdvicePayload, contains_generated_link
from jobinsight.llm.deepseek_client import DeepSeekResponse, TokenUsage
from jobinsight.career import planning
from jobinsight.career.store import Problem

CATALOG = Database(Path("/app/classroom.db"))


def ask_model(task, context):
    raw = json.loads(jobInsightAI(task, json.dumps(context, ensure_ascii=False)))
    if "error" in raw:
        raise Problem(429 if raw["error"].startswith("quota") else 502, "ai_" + raw["error"])
    return DeepSeekResponse(raw["content"], raw["model"], TokenUsage.from_payload(raw.get("usage")))


class BrowserClient:
    def __init__(self, task):
        self.task = task

    def chat_json(self, messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        action = self.task
        if action == "plan":
            payload.pop("history", None)
            change = payload.get("request", {})
            if change.get("mode") == "SELECTION":
                action = "revise"
                payload = {"request": change, "prioritySkills": payload["prioritySkills"]}
        return ask_model(action, payload)


def plan_context(store, owner, assessment_id):
    item = store.read(owner, "assessment", assessment_id)[0]
    if item["targetJob"]["source"] == planning.PERSONAL:
        raise Problem(403, "source_restricted")
    # Only use the learner's skill names and a short gap list, never the target JD or profile.
    return {field: item.get(field, [])[:24] for field in (
        "inputSkills", "matchedSkills", "missingSkills", "prioritySkills"
    )}


def augment(task, request, body):
    if task == "ask":
        if body.get("status") != "answered":
            return
        answer = ask_model("ask", {"question": redact(request["question"]), "matched": body["matched"],
                                   "metrics": body["points"][:12], "criteria": body["criteria"]})
        text = json.loads(answer.content)["answer"]
        if not isinstance(text, str) or not text.strip() or len(text) > 900 or contains_generated_link(text):
            raise ValueError()
        body.update(aiStatus="success", aiSummary=text)
        return
    data = body["data"]
    context = {field: data[field] for field in ("occupation", "sample_size", "user_skills")}
    for field in ("matched_skills", "unmatched_required_skills"):
        context[field] = data[field][:25]
    response = ask_model("advice", context)
    advice = CareerAdvicePayload.model_validate_json(response.content)
    if contains_generated_link(advice.model_dump_json()):
        raise ValueError()
    for entry in advice.learning_priorities:
        if entry.skill not in context["unmatched_required_skills"]:
            raise ValueError()
        data["learning_resources"][entry.skill] = learning.resources(entry.skill)
    data.update(ai_advice_status="success", ai_advice=advice.model_dump(),
                ai_model=response.model, ai_usage=response.usage.as_dict())


def snapshot_agent(task, live):
    # Treat each occupation as an addressable batch. The model only sees counters and IDs.
    with CATALOG.connect() as db:
        groups = db.execute("""SELECT occupation_category, COUNT(*) FROM jobs
            GROUP BY occupation_category ORDER BY occupation_category""").fetchall()
        if live:
            groups = [(row["agency"], int(row["total"])) for row in json.loads(jobInsightFeed(""))]
            if not groups:
                raise Problem(503, "ai_feed")
        samples = []
        pending = {i: row for i, row in enumerate(groups, 1)}
        trace, labels, seen = [], {}, set()
        clean = covered = tokens = used = calls = 0
        reason = "rounds"
        model = ""
        for index in range(task.rounds):
            context = dict(goal=task.goal, remaining=task.budget-used, rounds_left=task.rounds-index,
                           options=[dict(tool="read_batch", id=i, group=i, size=row[1]) for i,row in pending.items()],
                           history=[item["observations"] for item in trace])
            calls += 1
            response = ask_model("agent", context)
            model = response.model
            tokens += response.usage.total_tokens
            decision = agent.Decision.model_validate_json(response.content, strict=True)
            ids = decision.ids
            if decision.tool == "stop" and used and not ids:
                reason = "model_stop"
                break
            if (decision.tool != "read_batch" or not ids or len(ids) != len(set(ids))
                    or len(ids) > task.budget-used or any(i not in pending for i in ids)):
                reason = "invalid"
                break
            events = []
            for i in ids:
                group = pending.pop(i)[0]
                labels[i] = group
                rows = db.execute("""SELECT j.source,j.job_id,c.cleaning_status FROM jobs j
                    LEFT JOIN cleaned_job_descriptions c ON j.job_id=c.job_id AND j.source=c.source
                    WHERE j.occupation_category IS ?""", (group,)).fetchall()
                if live:
                    postings = json.loads(jobInsightFeed(group))
                    if not postings:
                        raise Problem(503, "ai_feed")
                    rows = [("nyc", r["job_id"], "clean" if len(r.get("job_description",""))>=100 else "")
                            for r in postings]
                    samples.extend(dict(id=r["job_id"], title=r.get("business_title",""), agency=group,
                                        date=r.get("posting_date","")[:10]) for r in postings)
                seen.update((row[0],row[1]) for row in rows)
                count = sum(row[2] == "clean" for row in rows)
                used += 1
                clean += count
                covered += int(count > 0)
                events.append(dict(id=i,group=i,status=200,records=len(rows),clean=count,unseen=0))
            trace.append(dict(tool=decision.tool, observations=events, tokens=response.usage.total_tokens,
                              reason=decision.reason))
            if used >= task.budget or not pending:
                reason = "budget" if pending else "complete"
                break
        return dict(source="nyc" if live else "snapshot", samples=samples,goal=task.goal,budget=task.budget,rounds=task.rounds,stop=reason,
                    calls=calls,tokens=tokens,model=model,trace=trace,labels=labels,requests=used,
                    records=sum(e["records"] for t in trace for e in t["observations"]),unique=len(seen),
                    clean=clean,covered=covered,unseen=0,snapshot=None)


def run_agent(request):
    source = request.get("source")
    if source not in ("studio", "snapshot", "nyc"):
        raise Problem(403, "agent_local_only")
    task = agent.Task.model_validate({**request, "source":"studio"})
    if source != "studio":
        return snapshot_agent(task, source == "nyc")
    return agent.run(task, CATALOG, client=BrowserClient("agent"))
