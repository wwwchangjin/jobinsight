"""Prepare local Pyodide files for build_pages.py in a separate build directory."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.request import urlopen

VERSION = "0.29.3"


def prepare(work):
    runtime = work / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    subprocess.run([shutil.which("npm"), "install", "--prefix", str(work), "--ignore-scripts",
                    "--no-audit", "--no-fund", "pyodide@" + VERSION], check=True)
    subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps",
                    "-d", str(runtime), "python-dotenv==1.2.5", "defusedxml==0.7.1", "pypdf==7.4.2"], check=True)
    source = work / "node_modules" / "pyodide"
    for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip"):
        shutil.copyfile(source / name, runtime / name)
    lock = json.loads((source / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]
    deps = set()

    def include(name):
        name = name.replace("_", "-")
        if name not in deps:
            deps.add(name)
            for child in lock[name]["depends"]:
                include(child)

    for name in ("fastapi", "sqlite3", "ssl", "hashlib", "requests", "httpcore", "h11", "lzma"):
        include(name)

    def download(package):
        meta = lock[package]
        dest = runtime / meta["file_name"]
        if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == meta["sha256"]:
            return
        with urlopen(f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/{dest.name}", timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != meta["sha256"]:
            raise ValueError(package)
        dest.write_bytes(data)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(download, sorted(deps)))
    with urlopen(f"https://raw.githubusercontent.com/pyodide/pyodide/{VERSION}/LICENSE", timeout=30) as response:
        (runtime / "PYODIDE-LICENSE.txt").write_bytes(response.read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    prepare(parser.parse_args().work.resolve())
