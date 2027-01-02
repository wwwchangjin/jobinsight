"""Pack a browser-only JobInsight build with an encrypted, validated classroom export."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile
import zlib

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from classroom_access import verify

ROOT = Path(__file__).resolve().parents[1]


def pack(runtime, destination, database, codefile):
    verify(database)
    wal = Path(str(database) + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise ValueError("Only use a closed classroom export")
    code = codefile.read_text(encoding="utf-8-sig").strip()
    if not code.isascii() or not code.isalnum() or len(code) < 12:
        raise ValueError("Use a random classroom code")
    output = destination / "runtime"
    output.mkdir(parents=True, exist_ok=True)
    snapshot = output / "classroom.bin"
    previous = snapshot.read_bytes() if snapshot.exists() else b""
    salt = previous[:16] if previous else os.urandom(16)
    nonce = os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", code.encode(), salt, 600000)
    compressed = zlib.compress(database.read_bytes(), 9)
    # Rebuilding the frontend must not invalidate existing tabs.
    if not previous or AESGCM(key).decrypt(previous[16:28], previous[28:], None) != compressed:
        snapshot.write_bytes(salt + nonce + AESGCM(key).encrypt(nonce, compressed, None))
    (destination / ".nojekyll").touch()
    index = destination / "index.html"
    html = index.read_text(encoding="utf-8")
    if 'rel="icon"' not in html:
        html = html.replace("<head>", """<head>
    <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%2317243d'/%3E%3Cpath d='M8 23v-7m8 7V8m8 15V12' stroke='white' stroke-width='3'/%3E%3C/svg%3E">
    <meta name="referrer" content="no-referrer">
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; connect-src 'self' https://jobinsight-ai-entry.pages.dev https://data.cityofnewyork.us; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'none'">""")
        index.write_text(html, encoding="utf-8", newline="\n")
    if (runtime / "PYODIDE-LICENSE.txt").is_file():
        shutil.copyfile(runtime / "PYODIDE-LICENSE.txt", output / "PYODIDE-LICENSE.txt")
    shutil.copyfile(ROOT / "deploy/browser/worker.js", destination / "worker.js")
    for filename in ["pyodide-lock.json", "pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip"]:
        shutil.copyfile(runtime / filename, output / filename)
    lock = json.loads((runtime / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]
    for package in ["libopenssl", "sqlite3", "hashlib", "ssl", "typing-extensions", "pydantic-core", "markupsafe", "lzma"]:
        info = lock[package]
        source = runtime / info["file_name"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(package)
        shutil.copyfile(source, output / source.name)
    files = subprocess.check_output(
        ["git", "ls-files", "backend/jobinsight/*.py", "config/*.json", "data/synthetic/studio/*"],
        cwd=ROOT, text=True,
    ).splitlines()
    with zipfile.ZipFile(output / "application.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(ROOT / "deploy/browser/bridge.py", "bridge.py")
        bundle.write(ROOT / "deploy/browser/cloud_ai.py", "cloud_ai.py")
        for name in files:
            bundle.write(ROOT / name, name)
        for wheel in runtime.glob("*-any.whl"):
            if wheel.name.startswith(("typing_extensions-", "micropip-")):
                continue
            with zipfile.ZipFile(wheel) as package:
                for member in package.namelist():
                    if member.endswith("/") or member.startswith("/") or ".." in member.split("/"):
                        continue
                    bundle.writestr(member, package.read(member))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("runtime", "destination", "database", "codefile"):
        parser.add_argument(arg, type=Path)
    pack(**vars(parser.parse_args()))
