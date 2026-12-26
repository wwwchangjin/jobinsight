"""Bounded, in-memory resume parser. Runs in a short-lived child process.

Only stdin carries the bytes. The extension is from a fixed allowlist, not a
filesystem path. XML is data only; Office applications and macros are never run.
"""

import base64
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 80_000
MAX_PAGES = 8
FORMATS = ("txt", "md", "docx", "pdf", "png", "jpg", "jpeg", "webp")


class InvalidResume(ValueError):
    pass


def document_text(data):
    from defusedxml import ElementTree as ET

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 500
            or sum(item.file_size for item in entries) > 32 * 1024**2
            or any(item.flag_bits & 1 or item.filename.lower().endswith("vbaproject.bin") for item in entries)
        ):
            raise InvalidResume("invalid_document")
        part = archive.getinfo("word/document.xml")
        if part.file_size > 5 * 1024**2:
            raise InvalidResume("invalid_document")
        root = ET.fromstring(archive.read(part), forbid_dtd=True)
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        if root.tag != namespace + "document":
            raise InvalidResume("invalid_document")
        paragraphs = []
        for block in root.iter(namespace + "p"):
            paragraph = "".join(
                (node.text or "") if node.tag == namespace + "t" else " "
                for node in block.iter()
                if node.tag in (namespace + "t", namespace + "br", namespace + "tab")
            )
            if paragraph.strip():
                paragraphs.append(paragraph)
        return "\n".join(paragraphs)


def recognize(image):
    if os.name != "nt":
        raise InvalidResume("ocr_unavailable")
    from PIL import ImageOps

    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        from PIL import Image

        layer = image.convert("RGBA")
        background = Image.new("RGB", image.size, "white")
        background.paste(layer, mask=layer.getchannel("A"))
        image = background
    image.thumbnail((2600, 2600))
    with io.BytesIO() as output:
        image.convert("L").save(output, "PNG")
        script = Path(__file__).with_name("windows_ocr.ps1")
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        job = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-NoLogo", "-File", str(script)],
            input=base64.b64encode(output.getvalue()),
            capture_output=True,
            timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    if job.returncode:
        raise InvalidResume("ocr_unavailable")
    return base64.b64decode(job.stdout).decode("utf-8")


def pdf_text(data):
    import pypdfium2 as pdf

    if not data.startswith(b"%PDF"):
        raise InvalidResume("invalid_document")
    with pdf.PdfDocument(data) as doc:
        if not 0 < len(doc) <= MAX_PAGES:
            raise InvalidResume("page_limit")
        parts, scans = [], 0
        for page in doc:
            width, height = page.get_size()
            if not all(math.isfinite(v) and 0 < v < 5000 for v in (width, height)):
                raise InvalidResume("invalid_document")
            layer = page.get_textpage()
            if layer.count_chars() > MAX_TEXT:
                raise InvalidResume("text_limit")
            text = layer.get_text_bounded()
            # Scans sometimes have only a page number in the text layer.
            if len(re.sub(r"[\W_\d\ufffd]", "", text)) < 8:
                scans += 1
                if scans > 4:
                    raise InvalidResume("scan_limit")
                bitmap = page.render(scale=min(2.5, 2450 / max(width, height)))
                try:
                    detected = recognize(bitmap.to_pil())
                    text = detected.strip() or text
                finally:
                    bitmap.close()
            parts.append(text)
            page.close()
    return "\n".join(parts), len(parts), scans


def decode(data, kind):
    if not data or len(data) > MAX_BYTES or kind not in FORMATS:
        raise InvalidResume("invalid_document")
    pages, scans = 1, 0
    if kind in ("txt", "md"):
        if data.startswith((b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8")):
            raise InvalidResume("invalid_document")
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030")
        if "\x00" in text:
            raise InvalidResume("invalid_document")
    elif kind == "docx":
        text = document_text(data)
    elif kind == "pdf":
        text, pages, scans = pdf_text(data)
    else:
        from PIL import Image

        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 12000:
                raise InvalidResume("image_limit")
            text, scans = recognize(image), 1
    text = re.sub(r"(?<=[\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])", "", text)
    if not text.strip():
        raise InvalidResume("empty_resume")
    if len(text) > MAX_TEXT:
        raise InvalidResume("text_limit")
    return dict(text=text, pages=pages, ocrPages=scans, format=kind.upper())


def main():
    try:
        result = decode(sys.stdin.buffer.read(MAX_BYTES + 1), sys.argv[-1])
    except InvalidResume as exc:
        result = {"error": str(exc)}
    except ImportError:
        result = {"error": "parser_unavailable"}
    except subprocess.TimeoutExpired:
        result = {"error": "parse_timeout"}
    except Exception:
        result = {"error": "invalid_document"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
