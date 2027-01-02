"""Serve the synthetic demo or a code-protected classroom export behind HTTPS."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend/dist"

SECRET_VARIABLES = (
    "DEEPSEEK_API_KEY",
    "DASHSCOPE_API_KEY",
    "QWEN_API_KEY",
    "JOBINSIGHT_QWEN_KEY",
    "BEIJING_OPEN_DATA_USER_KEY",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        default=os.getenv("JOBINSIGHT_HOST", "127.0.0.1"),
        help="监听地址；默认仅本机，容器或反向代理后使用 0.0.0.0。",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8787")),
        help="监听端口；默认读取 PORT 或 8787。",
    )
    parser.add_argument(
        "--allowed-hosts",
        default=os.getenv("JOBINSIGHT_ALLOWED_HOSTS", ""),
        help="允许的 Host 列表（逗号分隔，支持 *.example.com）。",
    )
    parser.add_argument(
        "--database",
        default=os.getenv("JOBINSIGHT_PUBLIC_DB", "data/public-showcase.db"),
        help="合成演示库路径；不存在时会自动构建并校验只含合成来源。",
    )
    parser.add_argument(
        "--forwarded-allow-ips",
        default=os.getenv("JOBINSIGHT_FORWARDED_ALLOW_IPS", "127.0.0.1"),
        help="可信代理地址，透传 X-Forwarded-* 的直连地址（逗号分隔）。",
    )
    parser.add_argument("--classroom", action="store_true", help="Require a sanitized classroom export and an access code.")
    options = parser.parse_args()
    code = os.environ.pop("JOBINSIGHT_CLASS_CODE", "")

    if not (FRONT / "index.html").is_file():
        raise SystemExit("请先在 frontend 目录运行 npm run build。")

    allowed = [host.strip() for host in options.allowed_hosts.split(",") if host.strip()]
    loopback = options.host in ("127.0.0.1", "localhost", "::1")
    if not allowed:
        if not loopback:
            raise SystemExit(
                "公网监听需要设置 JOBINSIGHT_ALLOWED_HOSTS 或 --allowed-hosts（逗号分隔，支持 *.example.com）。"
            )
        allowed = ["127.0.0.1", "localhost"]

    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT), str(ROOT / "scripts")]
    os.environ["JOBINSIGHT_PROJECT_ROOT"] = str(ROOT)
    os.environ["JOBINSIGHT_DEMO_MODE"] = "1"
    for name in SECRET_VARIABLES:
        os.environ.pop(name, None)

    destination = Path(options.database)
    if not destination.is_absolute():
        destination = ROOT / destination
    destination = destination.resolve()
    if options.classroom:
        import classroom_access
        classroom_access.verify(destination)
    elif not destination.exists():
        from jobinsight.insight.studio import build

        print(f"正在构建只含合成岗位的公开演示库：{destination}", flush=True)
        build(destination)

    from run_local import site, verify_demo

    if not options.classroom:
        verify_demo(destination)
    os.environ["JOBINSIGHT_API_DB_PATH"] = str(destination)

    import uvicorn
    from jobinsight.api.app import app

    application = site(app, allowed_hosts=allowed)
    if options.classroom:
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        classroom_access.protect(application, code)
        application.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)
    server = uvicorn.Server(
        uvicorn.Config(
            application,
            host=options.host,
            port=options.port,
            proxy_headers=True,
            forwarded_allow_ips=options.forwarded_allow_ips,
            limit_concurrency=32 if options.classroom else None,
            access_log=os.getenv("JOBINSIGHT_ACCESS_LOG") == "1",
            log_level="info",
        )
    )
    print(
        f"JobInsight 公网演示：http://{options.host}:{options.port}/  "
        f"允许的 Host：{', '.join(allowed)}",
        flush=True,
    )
    server.run()


if __name__ == "__main__":
    main()
