"""Access gate for one isolated, temporary classroom instance."""

from collections import deque
from contextlib import closing
import hmac
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>JobInsight · 课堂访问</title>
<style>
*{box-sizing:border-box}body{margin:0;font:16px/1.7 system-ui,"Microsoft Yahei",sans-serif;color:#133449;background:#eff5f6;min-height:100vh;display:grid;place-items:center;padding:20px}
main{max-width:450px;background:white;border:1px solid #d1e3e4;border-radius:22px;padding:clamp(25px,6vw,43px);box-shadow:0 16px 55px #11435810}
b{color:#05766e;font-size:19px}h1{font-size:28px;line-height:1.3;margin:30px 0 10px}
p{margin:0 0 24px;color:#496778}label{font-weight:600;font-size:14px}
button,input{display:block;width:100%;font:inherit;border-radius:10px;padding:12px 15px}
input{margin:6px 0 14px;border:1px solid #aec6cb}input:focus{outline:2px solid #0f877f}
button{cursor:pointer;background:#08766e;color:white;border:none;font-weight:600}
small{display:block;margin-top:24px;color:#567281}strong{display:block;color:#a13220;font-size:14px}
</style></head><body><main><b>JobInsight</b>
<h1>招聘数据与职业分析</h1><p>输入课堂访问码，查看真实岗位样本、探索技能关联，或使用示例简历体验匹配。</p>
<form method="post" action="/classroom/enter">
<label>课堂访问码<input type="password" name="code" required maxlength="64" autocomplete="off" placeholder="请输入共享访问码"></label>
<strong role="alert">MESSAGE</strong><button>进入课堂演示</button></form>
<small>限课程交流使用，请勿转发。样本来自 BOSS 直聘岗位摘要与北京市公共数据开放平台历史数据。请勿上传真实简历、个人资料或密钥。</small></main></body></html>"""
COOKIE = "__Host-ji-class"
HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def verify(path: Path):
    if path.name != "classroom.db" or not path.is_file():
        raise SystemExit("Select a separately exported classroom.db")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        sources = set(db.execute("SELECT name,dataset_type FROM data_sources"))
        if (
            db.execute("PRAGMA user_version").fetchone()[0] != 1201
            or sources
            != {("boss_zhipin", "classroom_boss"), ("beijing_open_20251201", "historical_open_data")}
            or db.execute(
                "SELECT 1 FROM data_sources WHERE llm_processing_allowed OR collection_allowed OR kind!='classroom_snapshot'"
            ).fetchone()
            or db.execute("SELECT 1 FROM raw_jobs").fetchone()
            or db.execute(
                "SELECT 1 FROM jobs WHERE job_description IS NOT NULL OR source NOT IN (SELECT name FROM data_sources)"
            ).fetchone()
            or db.execute(
                "SELECT 1 FROM cleaned_job_descriptions WHERE cleaning_version!='classroom_v1' OR (source='boss_zhipin' AND cleaned_jd NOT LIKE '课堂摘要 · %')"
            ).fetchone()
            or not db.execute("SELECT 1 FROM jobs").fetchone()
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise SystemExit("Refusing to serve an unverified classroom export")


def protect(app, code):
    if not code.isascii() or not 12 <= len(code) <= 64 or not code.isalnum():
        raise SystemExit("Set a random classroom code (12–64 letters or digits)")
    token = secrets.token_urlsafe(36)
    attempts = deque()

    @app.middleware("http")
    async def classroom(request: Request, call_next):
        path = request.url.path
        if path == "/classroom/enter" and request.method == "POST":
            now = time.monotonic()
            while attempts and attempts[0] < now - 60:
                attempts.popleft()
            if len(attempts) >= 30:
                return HTMLResponse(
                    PAGE.replace("MESSAGE", "尝试次数过多，请稍后再试。"), 429, headers=HEADERS
                )
            body = bytearray()
            async for part in request.stream():
                if len(body) + len(part) > 256:
                    return JSONResponse({"error": "invalid_request"}, 413, headers=HEADERS)
                body.extend(part)
            candidate = parse_qs(body.decode("utf8", "replace")).get("code", [""])[0].strip()
            if not hmac.compare_digest(candidate.encode(), code.encode()):
                attempts.append(now)
                return HTMLResponse(
                    PAGE.replace("MESSAGE", "访问码不正确，请重新输入。"), 403, headers=HEADERS
                )
            response = RedirectResponse("/", 303, headers=HEADERS)
            response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="lax", path="/")
            return response
        if not hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), token.encode()):
            if request.method == "GET" and not path.startswith(
                ("/api", "/assets", "/docs", "/redoc", "/openapi")
            ):
                return HTMLResponse(PAGE.replace("MESSAGE", ""), headers=HEADERS)
            return JSONResponse({"error": "classroom_access_required"}, 401, headers=HEADERS)
        if request.headers.get("sec-fetch-site") == "cross-site" and request.method not in {"GET", "HEAD"}:
            return JSONResponse({"error": "forbidden"}, 403, headers=HEADERS)
        if (
            request.headers.get("x-deepseek-api-key")
            or path.startswith(("/docs", "/redoc", "/openapi"))
            or (request.method == "POST" and path.rstrip("/") == "/api/studio/agent")
        ):
            return JSONResponse({"error": "classroom_offline"}, 403, headers=HEADERS)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response
