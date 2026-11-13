from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any


CLEANING_VERSION = "f1-deterministic-v1"
ZERO_WIDTH_RE = re.compile(r"[\u200B-\u200D\u2060\uFEFF]")
CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
PRIVATE_OR_REPLACEMENT_RE = re.compile(r"[\uE000-\uF8FF\uFFFD]")
SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>", re.I | re.S
)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.-])", re.I)
MOBILE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d){8}(?!\d)")
LANDLINE_RE = re.compile(r"(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)")
WECHAT_RE = re.compile(
    r"(?P<label>微信(?:号)?|微\s*信|wechat|weixin|vx)\s*[：:]?\s*"
    r"(?P<identifier>[A-Za-z][A-Za-z0-9_-]{5,19})",
    re.I,
)
QQ_RE = re.compile(
    r"(?P<label>QQ(?:号)?|扣扣)\s*[：:]?\s*(?P<identifier>[1-9]\d{4,11})(?!\d)",
    re.I,
)
AMBIGUOUS_CONTACT_RE = re.compile(
    r"加微信|添加微信|扫码联系|私聊|加好友|联系招聘者", re.I
)
PLAIN_SCRIPT_RE = re.compile(
    r"document\.(?:querySelector|getElementById)|window\.__|"
    r"(?:^|\s)function\s*\([^)]*\)\s*\{|console\.log\(",
    re.I,
)
PLAIN_CSS_RE = re.compile(
    r"^\s*[.#][A-Za-z_-][\w-]*\s*\{[^}]*"
    r"(?:display|position|font-size|color|margin|padding)\s*:",
    re.I,
)
TRUNCATION_ENDINGS = (
    "...",
    "…",
    "登录后查看",
    "登录查看完整内容",
    "展开全文",
)
NOISE_LINE_RE = re.compile(
    r"^(?:登录后查看完整内容|登录查看完整内容|登录/注册|请完成验证|"
    r"验证码|BOSS直聘安全提示|职位推荐|相似职位|相关推荐|"
    r"工商信息|展开全文)$",
    re.I,
)
NAVIGATION_LINE_RE = re.compile(
    r"^(?:首页\s*[|·>/]\s*)?(?:职位|公司|校园招聘|APP)(?:\s*[|·>/]\s*(?:职位|公司|校园招聘|APP)){2,}$"
)
REVIEW_FLAGS = frozenset(
    {
        "empty_jd",
        "too_short",
        "suspected_truncation",
        "abnormal_characters",
        "plain_script_or_css_noise",
        "ambiguous_contact_requires_review",
        "high_internal_repetition",
        "exact_duplicate_across_jobs",
        "occupation_category_anomaly",
        "unknown_occupation_category",
    }
)


class _TextHTMLParser(HTMLParser):
    BLOCK_TAGS = frozenset(
        {"p", "div", "br", "li", "ul", "ol", "section", "article", "h1", "h2", "h3", "tr"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        return "".join(self.parts)


@dataclass(frozen=True, slots=True)
class CleanedJD:
    cleaned_jd: str
    original_length: int
    cleaned_length: int
    cleaning_status: str
    quality_flags: tuple[str, ...]
    metrics: dict[str, Any]


def _replace_with_count(
    pattern: re.Pattern[str], replacement: str, text: str
) -> tuple[str, int]:
    return pattern.subn(replacement, text)


def _html_to_text(text: str) -> tuple[str, int, int]:
    script_style_blocks = len(SCRIPT_STYLE_RE.findall(text))
    without_blocks = SCRIPT_STYLE_RE.sub("\n", text)
    without_comments, comment_count = COMMENT_RE.subn("\n", without_blocks)
    if not HTML_TAG_RE.search(without_comments):
        return html.unescape(without_comments), script_style_blocks, comment_count
    parser = _TextHTMLParser()
    parser.feed(without_comments)
    parser.close()
    return parser.text(), script_style_blocks, comment_count


def _clean_lines(text: str) -> tuple[str, int, int]:
    kept: list[str] = []
    noise_removed = 0
    script_css_removed = 0
    blank_pending = False
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if not line:
            if kept:
                blank_pending = True
            continue
        if NOISE_LINE_RE.fullmatch(line) or NAVIGATION_LINE_RE.fullmatch(line):
            noise_removed += 1
            continue
        if PLAIN_SCRIPT_RE.search(line) or PLAIN_CSS_RE.search(line):
            script_css_removed += 1
            continue
        if blank_pending and kept and kept[-1] != "":
            kept.append("")
        kept.append(line)
        blank_pending = False
    return "\n".join(kept).strip(), noise_removed, script_css_removed


def _deduplicate_content(text: str) -> tuple[str, int, int]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    seen_paragraphs: set[str] = set()
    kept_paragraphs: list[str] = []
    repeated_paragraphs = 0
    repeated_characters = 0
    for paragraph in paragraphs:
        key = re.sub(r"\s+", " ", paragraph).casefold()
        if len(key) >= 20 and key in seen_paragraphs:
            repeated_paragraphs += 1
            repeated_characters += len(paragraph)
            continue
        seen_paragraphs.add(key)
        lines: list[str] = []
        seen_lines: set[str] = set()
        for line in paragraph.split("\n"):
            line_key = re.sub(r"\s+", " ", line).casefold()
            if len(line_key) >= 20 and line_key in seen_lines:
                repeated_paragraphs += 1
                repeated_characters += len(line)
                continue
            seen_lines.add(line_key)
            lines.append(line)
        kept_paragraphs.append("\n".join(lines))
    return "\n\n".join(kept_paragraphs).strip(), repeated_paragraphs, repeated_characters


def clean_jd_text(value: object) -> CleanedJD:
    original = "" if value is None else str(value)
    original_length = len(original)
    normalized = unicodedata.normalize("NFKC", original)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    flags: set[str] = set()
    if normalized != original:
        flags.add("unicode_nfkc_normalized")
    if ZERO_WIDTH_RE.search(normalized):
        flags.add("zero_width_characters_removed")
    if CONTROL_RE.search(normalized):
        flags.add("control_characters_removed")
    if PRIVATE_OR_REPLACEMENT_RE.search(normalized):
        flags.add("abnormal_characters")
    if normalized.strip().endswith(TRUNCATION_ENDINGS):
        flags.add("suspected_truncation")

    normalized = ZERO_WIDTH_RE.sub("", normalized)
    normalized = CONTROL_RE.sub("", normalized)
    had_html = bool(HTML_TAG_RE.search(normalized) or SCRIPT_STYLE_RE.search(normalized))
    text, script_style_blocks, comment_count = _html_to_text(normalized)
    if had_html:
        flags.add("html_removed")
    if script_style_blocks:
        flags.add("script_or_style_block_removed")
    if comment_count:
        flags.add("html_comment_removed")

    text, noise_lines_removed, script_css_lines_removed = _clean_lines(text)
    if noise_lines_removed:
        flags.add("page_noise_removed")
    if script_css_lines_removed:
        flags.add("plain_script_or_css_noise")

    contact_counts: dict[str, int] = {}
    text, contact_counts["email"] = _replace_with_count(
        EMAIL_RE, "[EMAIL_REDACTED]", text
    )
    text, contact_counts["mobile_phone"] = _replace_with_count(
        MOBILE_RE, "[PHONE_REDACTED]", text
    )
    text, contact_counts["landline_phone"] = _replace_with_count(
        LANDLINE_RE, "[PHONE_REDACTED]", text
    )
    text, contact_counts["wechat"] = _replace_with_count(
        WECHAT_RE, "微信:[WECHAT_REDACTED]", text
    )
    text, contact_counts["qq"] = _replace_with_count(
        QQ_RE, "QQ:[QQ_REDACTED]", text
    )
    if sum(contact_counts.values()):
        flags.add("direct_contact_redacted")
    if AMBIGUOUS_CONTACT_RE.search(text) and not re.search(
        r"\[(?:WECHAT|QQ|PHONE|EMAIL)_REDACTED\]", text
    ):
        flags.add("ambiguous_contact_requires_review")

    text, repeated_paragraphs, repeated_characters = _deduplicate_content(text)
    if repeated_paragraphs:
        flags.add("internal_repetition_removed")
    repetition_ratio = repeated_characters / max(len(text) + repeated_characters, 1)
    if repetition_ratio >= 0.25:
        flags.add("high_internal_repetition")

    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    cleaned_length = len(text)
    if not text:
        flags.add("empty_jd")
    elif cleaned_length < 120:
        flags.add("too_short")
    if cleaned_length > 20_000:
        flags.add("unusually_long")

    status = "needs_review" if flags & REVIEW_FLAGS else "clean"
    return CleanedJD(
        cleaned_jd=text,
        original_length=original_length,
        cleaned_length=cleaned_length,
        cleaning_status=status,
        quality_flags=tuple(sorted(flags)),
        metrics={
            "contact_redactions": contact_counts,
            "noise_lines_removed": noise_lines_removed,
            "script_css_lines_removed": script_css_lines_removed,
            "script_style_blocks_removed": script_style_blocks,
            "html_comments_removed": comment_count,
            "repeated_paragraphs_removed": repeated_paragraphs,
            "repeated_characters_removed": repeated_characters,
            "internal_repetition_ratio": round(repetition_ratio, 4),
        },
    )


__all__ = ["CLEANING_VERSION", "CleanedJD", "REVIEW_FLAGS", "clean_jd_text"]
