"""Serve the Vue build and API on a single loopback socket. No remote listener."""

import argparse
from pathlib import Path
import os
import socket
import sqlite3
from contextlib import closing
import sys
import threading
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend/dist"
PAGES = (
    "",
    "jobs",
    "jobs/{job_id}",
    "skills",
    "ask",
    "resume",
    "career-advice",
    "assessments",
    "career-plans",
    "profile",
    "login",
    "register",
    "lab",
    "quality",
)


def site(application, allowed_hosts=None):
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    hosts = list(allowed_hosts) if allowed_hosts is not None else ["127.0.0.1", "localhost", "testserver"]
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    application.mount("/assets", StaticFiles(directory=FRONT / "assets"), name="assets")

    def index():
        return FileResponse(
            FRONT / "index.html",
            headers={
                "Cache-Control": "no-cache",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
                    "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; "
                    "base-uri 'none'; form-action 'self'"
                ),
            },
        )

    for page in PAGES:
        application.add_api_route("/" + page, index, methods=["GET"], include_in_schema=False)
    return application


def verify_demo(path: Path):
    """Fail closed before the API opens this database or its private sidecar."""
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            sources = db.execute("SELECT name,dataset_type FROM data_sources").fetchall()
            count, expected = db.execute(
                "SELECT count(*),sum(source='studio_synthetic') FROM jobs"
            ).fetchone()
            if sources == [("studio_synthetic", "synthetic_demo")] and count and count == expected:
                return
    except sqlite3.Error:
        pass
    raise SystemExit(
        "演示库不完整或混有其他来源。已停止启动，请检查并备份 data/showcase.db 后再使用演示模式。"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--showcase", action="store_true", help="Build or reuse a synthetic-only database.")
    parser.add_argument("--port", type=int, default=0, help="Default to a free local port.")
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()
    if not (FRONT / "index.html").is_file():
        raise SystemExit("请先在 frontend 目录运行 npm run build。")
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
    os.environ["JOBINSIGHT_PROJECT_ROOT"] = str(ROOT)
    if options.showcase:
        os.environ["JOBINSIGHT_DEMO_MODE"] = "1"
        for name in (
            "DEEPSEEK_API_KEY",
            "DASHSCOPE_API_KEY",
            "QWEN_API_KEY",
            "JOBINSIGHT_QWEN_KEY",
            "BEIJING_OPEN_DATA_USER_KEY",
        ):
            os.environ.pop(name, None)
        destination = ROOT / "data/showcase.db"
        if not destination.exists():
            from jobinsight.insight.studio import build

            print("正在从本地合成数据源建立独立演示库…", flush=True)
            build(destination)
        verify_demo(destination)
        os.environ["JOBINSIGHT_API_DB_PATH"] = str(destination)

    import uvicorn
    from jobinsight.api.app import app

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", options.port))
        listener.listen(128)
        port = listener.getsockname()[1]
        address = f"http://127.0.0.1:{port}/"
        print(f"JobInsight  {address}    按 Ctrl+C 退出", flush=True)
        server = uvicorn.Server(
            uvicorn.Config(
                site(app),
                host="127.0.0.1",
                port=port,
                access_log=False,
                log_level="warning",
                proxy_headers=False,
            )
        )
        if not options.no_browser and os.getenv("JOBINSIGHT_NO_BROWSER") != "1":
            opener = threading.Timer(0.7, webbrowser.open, args=(address,))
            opener.daemon = True
            opener.start()
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
