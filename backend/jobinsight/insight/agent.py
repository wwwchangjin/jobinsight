"""Bounded tool-using collector. The model sees only opaque IDs and counts."""

from __future__ import annotations

import json
import os
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

import requests
from pydantic import Field

from jobinsight.career.store import Payload, Problem
from jobinsight.collectors import boss_public
from jobinsight.collectors.base import CollectorError
from jobinsight.collectors.boss_automation import (
    BossExecutionSettings,
    BossLocalExecutionError,
)
from jobinsight.collectors.boss_tasks import (
    DEFAULT_PLAN_ROOT,
    load_manifest,
    resolve_output_path,
)
from jobinsight.collectors.boss_validation import (
    require_valid_preflight,
    validate_boss_json,
)
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector
from jobinsight.config import get_source_policy
from jobinsight.db import Database
from jobinsight.llm.deepseek_client import (
    DeepSeekAPIError,
    DeepSeekClient,
    MissingAPIKeyError,
)
from jobinsight.pipeline import run_collection
from jobinsight.policy import assert_collectable

from . import studio


def previous_public_run():
    if os.getenv("JOBINSIGHT_DEMO_MODE") == "1":
        return None
    try:
        files = [
            p
            for p in boss_public.PUBLIC_ROOT.glob("*/run.json")
            if p.resolve().is_relative_to(boss_public.PUBLIC_ROOT.resolve()) and p.stat().st_size <= 64000
        ]
        if files:
            path = max(files, key=lambda p: p.stat().st_mtime_ns)
            report = json.loads(path.read_text(encoding="utf-8"))
            if (
                isinstance(report, dict)
                and report.get("snapshot") == path.parent.name
                and report.get("source") == "public"
                and isinstance(report.get("trace"), list)
            ):
                return report
    except (OSError, ValueError):
        pass
    return None


def snapshot_counts(report, catalog):
    """Compare saved listing IDs to the current database, independently of collection time."""
    if not report or not report.get("snapshot") or report.get("source") != "public":
        return None
    snapshot = report["snapshot"]
    if (
        not isinstance(snapshot, str)
        or len(snapshot) != 32
        or not all(c in "0123456789abcdef" for c in snapshot)
    ):
        return None
    try:
        folder = boss_public.PUBLIC_ROOT / snapshot
        if folder.resolve().parent != boss_public.PUBLIC_ROOT.resolve():
            return None
        rows = boss_public.adapter(folder).request_page(1).records
        keys = {row["job_id"] for row in rows}
        with catalog.connect() as conn:
            matched = [
                r
                for r in conn.execute(
                    "SELECT job_id,city,occupation_category FROM jobs WHERE source='boss_zhipin'"
                )
                if r[0] in keys
            ]
        return dict(
            present=len(matched),
            cities=len({r[1] for r in matched if r[1]}),
            categories=len({r[2] for r in matched if r[2]}),
        )
    except (OSError, ValueError, CollectorError, BossLocalExecutionError):
        return None


class Task(Payload):
    source: Literal["boss", "studio", "public"]
    goal: Literal["coverage", "quality"] = "coverage"
    rounds: int = Field(default=3, ge=1, le=4, strict=True)
    budget: int = Field(default=8, ge=1, le=16, strict=True)
    scenario: Literal["normal", "retry", "limited"] = "normal"
    confirm: Literal[True]
    allowPublic: bool = Field(default=False, strict=True)


class Decision(Payload):
    tool: Literal["fetch_home", "fetch_public", "read_batch", "fetch_page", "fetch_details", "stop"]
    ids: list[int] = Field(max_length=4)
    reason: str = Field(min_length=1, max_length=120)


SYSTEM = """你是采集调度 Agent。根据目标、剩余轮次、预算、可用动作和历史观测，每轮决定一个工具。
返回单个 JSON 对象 {"tool":"read_batch","ids":[1,2],"reason":"简短中文调度依据"}。
只能选择 options 中同一 tool 的 id，正整数且不重复，最多 min(4,remaining) 个。
fetch_home 读取唯一公开首页；fetch_public 按编号读取公开详情，每轮只选1条，合计最多3条。\nread_batch 读取已有导出并核验去重；fetch_page 读取下一页，消耗一次预算；
fetch_details 每个编号请求一份详情。stop 只在无法取得收益时用，ids 为空。
group 是类别编号，0 代表下一页。prior 是主库合格详情数量，seen 是本次该组合格数。
coverage 目标优先覆盖更多类别，quality 目标优先得到更多合格详情。结合前轮反馈调整。
首次有数据时必须采集，避免只翻页不取详情。不要输出思维过程，只给简洁、可验证的操作说明。"""


def discover(root=DEFAULT_PLAN_ROOT):
    if os.getenv("JOBINSIGHT_DEMO_MODE") == "1" or not root.is_dir():
        return []
    try:
        BossExecutionSettings.load().require_existing_json_processing()
        policy = get_source_policy("boss_zhipin")
        if not policy.display_allowed or not policy.llm_processing_allowed:
            return []
    except (BossLocalExecutionError, OSError, ValueError):
        return []
    found = []
    for path in sorted(root.glob("*/*/manifest.json"), reverse=True):
        if not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > 32768:
            continue
        try:
            manifest = load_manifest(path)
            listing = resolve_output_path(path, manifest.list_output)
            details = resolve_output_path(path, manifest.detail_output)
            if any(
                p.parent != path.parent.resolve()
                or p.suffix != ".json"
                or (p.exists() and p.stat().st_size > 16_000_000)
                for p in (listing, details)
            ):
                continue
            if listing.is_file():
                found.append((manifest, listing, details if details.is_file() else None))
        except (OSError, ValueError, TypeError):
            continue
        if len(found) == 64:
            break
    return found


def read_batch(batch, database):
    manifest, listing, details = batch
    require_valid_preflight(
        validate_boss_json(
            listing,
            details,
            expected_keyword=manifest.keyword,
            expected_city=manifest.city,
            occupation_category=manifest.occupation_category,
            planned_detail_count=manifest.max_details,
            require_occupation=True,
        )
    )
    adapter = BossZhipinJSONCollector(
        listing,
        details,
        policy=get_source_policy("boss_zhipin"),
        occupation_category=manifest.occupation_category,
        search_keyword=manifest.keyword,
    )
    return run_collection(adapter, database).items_fetched


class Session:
    def __init__(self, task, database, catalog, batches, port):
        self.task, self.db, self.port = task, database, port
        self.actions, self.labels, self.rows = {}, {}, {}
        self.prior, self.seen = Counter(), Counter()
        self.known, self.imported = set(), set()
        self.sequence = self.received = self.used = self.candidates = 0
        self.restricted = False
        self.public_jobs, self.details, self.snapshot = [], [], None
        if task.source in ("boss", "public"):
            with catalog.connect() as conn:
                for key, group, full in conn.execute(
                    "SELECT job_id,occupation_category,detail_status FROM jobs WHERE source='boss_zhipin'"
                ):
                    self.known.add(key)
                    if full == "full_jd":
                        self.prior[group] += 1
            if task.source == "public":
                try:
                    self.live = boss_public.PublicFeed()
                except BossLocalExecutionError:
                    raise Problem(403, "agent_public_scope") from None
                self.offer("fetch_home", "", None)
            for batch in batches:
                self.offer("read_batch", batch[0].occupation_category, batch)
        else:
            self.offer("fetch_page", "", 1)

    def offer(self, tool, group, value):
        self.sequence += 1
        if group:
            self.labels.setdefault(group, len(self.labels) + 1)
        self.actions[self.sequence] = tool, group, value

    def options(self):
        return [
            dict(
                id=i,
                tool=tool,
                group=self.labels.get(group, 0),
                prior=self.prior[group],
                seen=self.seen[group],
            )
            for i, (tool, group, _) in self.actions.items()
        ]

    def execute(self, choice):
        ids = choice.ids
        if choice.tool == "stop":
            if ids or not self.used:
                raise ValueError("invalid stop")
            return []
        if (
            not ids
            or (choice.tool == "fetch_public" and len(ids) != 1)
            or len(set(ids)) != len(ids)
            or len(ids) > self.task.budget - self.used
            or any(i not in self.actions or self.actions[i][0] != choice.tool for i in ids)
        ):
            raise ValueError("invalid action")
        events = []
        for i in ids:
            tool, group, value = self.actions.pop(i)
            self.used += 1
            status, count, clean, new = 200, 0, 0, 0
            if tool == "fetch_home":
                status, body = self.live.get("/")
                if status == 200:
                    self.public_jobs = boss_public.parse_home(body)
                    count = len(self.public_jobs)
                    groups = set()
                    for job in self.public_jobs:
                        if job["job_id"] not in self.known:
                            new += 1
                            label = job["occupation_category"]
                            path = job["job_link"].removeprefix(boss_public.BASE.rstrip("/"))
                            if label not in groups and not path.startswith("/job_detail/l"):
                                groups.add(label)
                                self.offer("fetch_public", label, job)
            elif tool == "fetch_public":
                status, page = self.live.get(value["job_link"].removeprefix(boss_public.BASE.rstrip("/")))
                if status == 200:
                    body = boss_public.parse_detail(page)
                    if not body:
                        status = 422
                    else:
                        cleaned = studio.clean_jd_text(body)
                        if cleaned.cleaning_status == "clean":
                            self.details.append(dict(job_id=value["job_id"], jd=cleaned.cleaned_jd))
                            clean = 1
            elif tool == "read_batch":
                count = read_batch(value, self.db)
                with self.db.connect() as db:
                    for key, body in db.execute("SELECT job_id,job_description FROM jobs"):
                        if key not in self.imported:
                            self.imported.add(key)
                            new += int(key not in self.known)
                            clean += int(bool(body) and studio.clean_jd_text(body).cleaning_status == "clean")
            elif tool == "fetch_page":
                status, data = studio.fetch(self.port, f"/jobs/{value}")
                if status == 200:
                    for item in data["items"]:
                        key = item["job_id"]
                        if key not in self.rows:
                            self.rows[key] = dict(job_id=key, list=item, metadata={"page": value})
                            if item["detailAvailable"]:
                                self.offer("fetch_details", item["occupation_category"], key)
                    count = len(data["items"])
                    if data["more"] and value < 10:
                        self.offer("fetch_page", "", value + 1)
            else:
                status, data = studio.fetch(self.port, "/detail/" + value)
                if status == 200 and data.get("job_id") == value:
                    self.rows[value]["detail"] = data
                    clean = int(studio.clean_jd_text(data.get("jd")).cleaning_status == "clean")
                elif status == 503 and not self.rows[value].get("retried"):
                    self.rows[value]["retried"] = True
                    self.offer(tool, group, value)
            self.received += count
            self.candidates += new
            self.seen[group] += clean
            events.append(
                dict(
                    id=i,
                    group=self.labels.get(group, 0),
                    status=status,
                    records=count,
                    clean=clean,
                    unseen=new,
                )
            )
            if status in (401, 403, 429) or (self.task.source == "public" and status != 200):
                self.restricted = True
                break
        return events

    def finish(self):
        if self.public_jobs:
            self.snapshot = uuid4().hex
            adapter = boss_public.stage(
                boss_public.PUBLIC_ROOT / self.snapshot, self.public_jobs, self.details
            )
            run_collection(adapter, self.db)
            self.imported.update(j["job_id"] for j in self.public_jobs)
        if self.rows:
            studio.join_csv(self.rows)
            run_collection(studio.StudioCollector(list(self.rows.values())), self.db)
            self.imported.update(self.rows)
        return dict(
            snapshot=self.snapshot,
            requests=self.used,
            records=self.received,
            unique=len(self.imported),
            unseen=self.candidates,
            clean=sum(self.seen.values()),
            covered=sum(n > 0 for n in self.seen.values()),
            labels={v: k for k, v in self.labels.items()},
        )


def run(task, catalog, client=None, root=DEFAULT_PLAN_ROOT):
    if task.source == "public":
        if (
            not task.allowPublic
            or task.budget > 4
            or os.getenv("JOBINSIGHT_DEMO_MODE") == "1"
            or not get_source_policy("boss_zhipin").display_allowed
        ):
            raise Problem(403, "agent_public_scope")
    batches = discover(root) if task.source == "boss" else []
    if task.source == "boss" and not batches:
        raise Problem(409, "agent_no_batches")
    if task.source == "studio":
        assert_collectable(studio.POLICY)
    try:
        model = client or DeepSeekClient(max_retries=0, timeout_seconds=30)
    except MissingAPIKeyError:
        raise Problem(409, "agent_no_key") from None
    trace, history = [], []
    reason, calls, tokens, name = "rounds", 0, 0, ""
    feed = studio.local_feed(task.scenario) if task.source == "studio" else nullcontext()
    with TemporaryDirectory(prefix="ji-agent-") as tmp, feed as port:
        session = Session(task, Database(Path(tmp) / "trial.db"), catalog, batches, port)
        for step in range(task.rounds):
            state = dict(
                goal=task.goal,
                remaining=task.budget - session.used,
                rounds_left=task.rounds - step,
                options=session.options(),
                history=history,
            )
            calls += 1
            try:
                response = model.chat_json(
                    [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": json.dumps(state, separators=(",", ":"))},
                    ],
                    max_tokens=512,
                )
                name = response.model
                tokens += response.usage.total_tokens
                choice = Decision.model_validate_json(response.content, strict=True)
                events = session.execute(choice)
            except DeepSeekAPIError:
                reason = "model_error"
                break
            except (CollectorError, OSError, KeyError, BossLocalExecutionError, requests.RequestException):
                reason = "source_error"
                break
            except ValueError:
                reason = "invalid"
                break
            history.append(dict(tool=choice.tool, observations=events))
            trace.append(dict(**history[-1], reason=choice.reason, tokens=response.usage.total_tokens))
            if session.restricted:
                reason = "restricted"
                break
            if choice.tool == "stop":
                reason = "model_stop"
                break
            if session.used >= task.budget or not session.actions:
                reason = "budget" if session.used >= task.budget else "complete"
                break
        result = dict(
            source=task.source,
            goal=task.goal,
            budget=task.budget,
            rounds=task.rounds,
            stop=reason,
            calls=calls,
            tokens=tokens,
            model=name,
            trace=trace,
            **session.finish(),
        )
        if session.snapshot:
            path = boss_public.PUBLIC_ROOT / session.snapshot / "run.json"
            path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return result
