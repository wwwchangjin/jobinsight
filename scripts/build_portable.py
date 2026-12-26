"""Create a Windows x64 demo with its own runtime and no project databases.

Run from the project's clean Windows CPython 3.11 virtual environment after the
Vue production build. Only the listed source trees and packages are exported.
"""

from __future__ import annotations

import argparse
from collections import Counter
from importlib import metadata
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(sys.base_prefix)
SITE = Path(sys.prefix) / "Lib/site-packages"
CONFIG = (
    "data_sources.json",
    "settings.example.toml",
    "skill_normalization.json",
    "boss_occupation_mapping.json",
    "learning_resources.json",
)
DEMO = ("enrichment.csv", "positions.json", "retrieval.json")
DEPENDENCIES = set(
    """
    annotated-doc annotated-types anyio certifi charset-normalizer click defusedxml fastapi
    h11 httpcore httpx idna packaging pillow pydantic pydantic-core pypdfium2 python-dotenv
    requests starlette typing-extensions typing-inspection urllib3 uvicorn websocket-client
""".split()
)
OPTIONAL = {"colorama", "opentelemetry-api", "importlib-metadata", "zipp", "sniffio"}
FRONT_LIBRARIES = (
    "vue",
    "vue-router",
    "@vue/runtime-core",
    "@vue/runtime-dom",
    "@vue/reactivity",
    "@vue/shared",
    "axios",
)
SKIP_LIBS = {
    "sqlite3/test",
    "test",
    "tests",
    "__pycache__",
    "ensurepip",
    "idlelib",
    "tkinter",
    "turtledemo",
    "venv",
    "distutils",
    "lib2to3",
    "site-packages",
    "turtle.py",
    "pydoc_data",
    "__phello__",
    "__hello__.py",
    "antigravity.py",
}
DENY = {".env", ".git", "node_modules", "__pycache__", "direct_url.json", "settings.toml"}
NO_SUFFIX = {".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".log", ".pth", ".db-wal", ".db-shm"}


def package_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def checked(base, source):
    resolved = source.resolve(strict=True)
    if not resolved.is_relative_to(base.resolve()) or not resolved.is_file():
        raise ValueError(f"Not a regular file inside {base}: {source.name}")
    return resolved.read_bytes()


class DemoArchive:
    def __init__(self, archive):
        self.archive = archive
        self.files = set()
        self.groups = Counter()

    def add(self, name, data, compressed=True):
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or not path.parts
            or ".." in path.parts
            or "\\" in name
            or ":" in name
            or set(path.parts) & DENY
            or path.suffix.lower() in NO_SUFFIX
            or path.name.startswith(".env")
            or name.lower() in self.files
        ):
            raise ValueError(f"Unexpected or duplicate path in demo: {name}")
        self.files.add(name.lower())
        self.groups[path.parts[0]] += 1
        self.archive.writestr(
            "JobInsight/" + name, data, compress_type=ZIP_DEFLATED if compressed else ZIP_STORED
        )

    def runtime(self):
        for name in (
            "python.exe",
            "python3.dll",
            "python311.dll",
            "vcruntime140.dll",
            "vcruntime140_1.dll",
            "LICENSE.txt",
        ):
            self.add("runtime/" + name, checked(RUNTIME, RUNTIME / name))
        for item in sorted((RUNTIME / "DLLs").iterdir()):
            if (
                item.suffix.lower() in (".dll", ".pyd")
                and "test" not in item.stem
                and not item.stem.startswith(("tk", "_tk", "tcl"))
            ):
                self.add("runtime/DLLs/" + item.name, checked(RUNTIME, item))
        # Avoid extracting hundreds of standard library files or consulting a host Python.
        lib = RUNTIME / "Lib"
        buffer = io.BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED, compresslevel=6) as inner:
            for folder, dirs, files in os.walk(lib):
                dirs[:] = sorted(set(dirs) - SKIP_LIBS)
                for name in sorted(files):
                    if name not in SKIP_LIBS and name.endswith(".py"):
                        source = Path(folder) / name
                        inner.writestr(source.relative_to(lib).as_posix(), checked(lib, source))
        self.add("runtime/python311.zip", buffer.getvalue(), compressed=False)
        self.add("runtime/python311._pth", b"python311.zip\n.\nDLLs\nLib/site-packages\n")
        versions = {}
        for dist in metadata.distributions(path=[str(SITE)]):
            name = package_name(dist.metadata["Name"])
            if name not in DEPENDENCIES | OPTIONAL:
                continue
            versions[name] = dist.version
            licenses = []
            for relative in dist.files or ():
                path = PurePosixPath(relative)
                if (
                    {"..", "__pycache__"} & set(path.parts)
                    or path.is_absolute()
                    or path.suffix in NO_SUFFIX
                    or path.name in ("RECORD", "INSTALLER", "REQUESTED", "direct_url.json")
                ):
                    continue
                data = checked(SITE, SITE.joinpath(*path.parts))
                if "licen" in path.as_posix().lower() or path.name.lower().startswith(("notice", "copying")):
                    licenses.append(b"\n----- " + str(path).encode() + b" -----\n" + data + b"\n")
                    if ".dist-info" in path.parts[0]:
                        continue
                self.add("runtime/Lib/site-packages/" + str(path), data)
            if not licenses:
                raise ValueError(f"No licensing information available for {name}")
            self.add("licenses/python/" + name + ".txt", b"".join(licenses))
        if missing := DEPENDENCIES - versions.keys():
            raise ValueError(f"Install the missing dependencies in this venv first: {sorted(missing)}")
        self.add(
            "licenses/runtime.json",
            json.dumps(
                {"CPython": sys.version.split()[0], "packages": versions}, sort_keys=True, indent=2
            ).encode(),
        )

    def project(self):
        for name in [
            "scripts/run_local.py",
            "启动演示.cmd",
            "pyproject.toml",
            *("config/" + file for file in CONFIG),
            *("data/synthetic/studio/" + file for file in DEMO),
        ]:
            self.add(name, checked(ROOT, ROOT / name))
        for source in sorted((ROOT / "backend/jobinsight").rglob("*")):
            if source.suffix == ".py" or source.name == "windows_ocr.ps1":
                self.add(source.relative_to(ROOT).as_posix(), checked(ROOT, source))
        dist = ROOT / "frontend/dist"
        self.add("frontend/dist/index.html", checked(ROOT, dist / "index.html"))
        for source in sorted((dist / "assets").iterdir()):
            if source.suffix in (".js", ".css", ".svg", ".woff2"):
                data = checked(ROOT, source)
                if re.search(rb"\bsk-[a-zA-Z0-9_-]{24,}", data):
                    raise ValueError("Check frontend configuration before exporting this build.")
                self.add("frontend/dist/assets/" + source.name, data)
        if self.groups["frontend"] < 3:
            raise ValueError("The frontend production build is incomplete.")
        for name in FRONT_LIBRARIES:
            module = ROOT / "frontend/node_modules" / name
            self.add("licenses/web/" + name.replace("/", "-") + ".txt", checked(module, module / "LICENSE"))
        self.add(
            "示例简历.txt",
            (
                "示例简历 · 所有信息均为虚构\r\n教育背景：计算机科学与技术 本科\r\n工作经验：2 年\r\n"
                "技能：Python、Excel、Git、MySQL、SQL、Linux\r\n"
                "项目经历：使用 Python 和 Pandas 检查订单数据，与同事进行团队协作。\r\n"
                "学习计划：计划学习 FastAPI、Docker 和 Redis。\r\n"
            ).encode("utf-8-sig"),
        )


def build(output):
    if os.name != "nt" or sys.version_info[:2] != (3, 11) or struct.calcsize("P") != 8:
        raise SystemExit("The portable build requires Windows x64 CPython 3.11.")
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Use the project virtual environment.")
    output = output.resolve()
    if output.exists() or output.suffix.lower() != ".zip":
        raise SystemExit("Select a new .zip output file. Existing files are never replaced.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        path = Path(tmp) / "demo.zip"
        with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=6) as archive:
            demo = DemoArchive(archive)
            demo.runtime()
            demo.project()
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("ZIP integrity test failed.")
        path.rename(output)
    print(f"{output.name} · {len(demo.files)} files · {output.stat().st_size / 1024**2:.1f} MiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
