"""Run the existing ASGI app in one isolated browser worker without a TCP server."""

import io
import json
import os
import sqlite3
from contextlib import closing
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import anyio.to_thread

os.environ.update(
    JOBINSIGHT_PROJECT_ROOT="/app",
    JOBINSIGHT_API_DB_PATH="/app/classroom.db",
    JOBINSIGHT_DEMO_MODE="1",
)
sys.path.insert(0, "/app/backend")


async def inline(func, *args, **kwargs):
    # The WASM worker is already off the UI thread. It has no OS thread pool.
    return func(*args)


anyio.to_thread.run_sync = inline
from jobinsight.api.app import create_app
import cloud_ai

cloud_ai.planning.context_for = cloud_ai.plan_context
app = create_app(planning_client_factory=lambda _: cloud_ai.BrowserClient("plan"))
from jobinsight.insight import resume, resume_reader
from jobinsight.career.store import Problem


def pdf_text(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted or len(reader.pages) > resume_reader.MAX_PAGES:
        raise resume_reader.InvalidResume("invalid_document")
    texts = [page.extract_text() for page in reader.pages]
    return "\n".join(texts), len(texts), 0


def parse(data, kind):
    if kind not in ("txt", "md", "docx", "pdf"):
        raise Problem(415, "unsupported_format")
    try:
        return resume_reader.decode(bytes(data), kind)
    except resume_reader.InvalidResume as exc:
        raise Problem(422, str(exc)) from None
    except Exception:
        raise Problem(422, "invalid_document") from None


resume_reader.pdf_text = pdf_text
resume.read_document = parse


def snapshot_state():
    """Exclude recomputable search vectors from the tab's encrypted session."""
    path = Path("/app/session.db")
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("ATTACH DATABASE '/app/classroom.career.db' AS source")
        with db:
            for table in ("accounts", "sessions", "records", "evidence_reviews"):
                schema = db.execute(
                    "SELECT sql FROM source.sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()[0]
                db.execute(schema)
                db.execute(f"INSERT INTO main.{table} SELECT * FROM source.{table}")


def response(result, status=200):
    return json.dumps({"status": status, "headers":{"content-type":"application/json"},
                       "body":json.dumps(result,ensure_ascii=False)},ensure_ascii=False)


async def dispatch(meta, payload):
    try:
        return await handle(meta, payload)
    except Problem as exc:
        return response({"error":exc.code}, exc.status)
    except (ValueError, KeyError, TypeError):
        return response({"error":"ai_provider_response"}, 502)


async def handle(meta, payload):
    req = json.loads(meta)
    url = urlsplit(req["url"])
    path = unquote(url.path)
    method = req["method"]
    headers = req["headers"]
    path = path.rstrip("/")
    has_key = bool(headers.get("x-deepseek-api-key"))
    if not path.startswith("/api/"):
        return json.dumps({"status": 403, "body": '{"error":"classroom_offline"}', "headers": {}})
    body = bytes(payload.to_py())
    task = None
    if path == "/api/studio/agent" and method == "POST":
        if not has_key or headers.get("x-jobinsight-run") != "agent":
            raise Problem(400, "ai_api_key")
        return response(cloud_ai.run_agent(json.loads(body)))
    if method == "POST" and path in ("/api/insight/ask","/api/career/advice"):
        data = json.loads(body)
        option = "useLLM" if path.endswith("/ask") else "generate_ai_advice"
        if data.get(option):
            if not has_key:
                raise Problem(400, "ai_api_key")
            task = "ask" if path.endswith("/ask") else "advice"
            # Resolve statistics locally, without authorizing external processing of job text.
            data[option] = False
            body = json.dumps(data).encode()
    headers["content-length"] = str(len(body))
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "scheme": "https",
        "path": path, "query_string": url.query.encode(), "root_path": "",
        "client": ("browser", 0), "server": ("classroom", 443),
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    first = messages[0]
    if task and first["status"] == 200:
        result = json.loads(b"".join(m["body"] for m in messages[1:]))
        cloud_ai.augment(task, data, result)
        return response(result)
    return json.dumps({
        "status": first["status"],
        "headers": {k.decode(): v.decode() for k, v in first["headers"]},
        "body": b"".join(m["body"] for m in messages[1:]).decode(),
    }, ensure_ascii=False)
