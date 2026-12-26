"""Conservative numeric filters for local job questions.

All monetary comparisons operate on an advertised monthly interval. We do not
annualize non-monthly records or treat an unknown requirement as zero.
"""

from dataclasses import dataclass
from decimal import Decimal
import operator
import re

from .evidence import monthly

UNITS = {"万": 10000, "万元": 10000, "w": 10000, "k": 1000, "千": 1000, "千元": 1000, "元": 1}
OPERATORS = {
    "≥": (operator.ge, ("不低于", "至少", "大于等于", "不少于", "≥", ">=", "以上", "起", "+")),
    ">": (operator.gt, ("超过", "高于", "大于", ">")),
    "≤": (operator.le, ("不超过", "至多", "不高于", "小于等于", "最多", "≤", "<=", "以下", "以内")),
    "<": (operator.lt, ("低于", "小于", "不足", "<")),
}
SYMBOLS = {word: symbol for symbol, (_, phrases) in OPERATORS.items() for word in phrases}
TERM = r"(?<![a-z0-9_.])"
NUMBER = r"\d{1,6}(?:\.\d{1,2})?"
UNIT = r"(?:万元|千元|万|千|w|k|元)"
MONTH = r"(?:月薪|月收入|薪资|薪酬|工资)"
RANGE = re.compile(
    TERM + rf"(?:{MONTH}(?:区间)?(?:在|为)?)?\s*({NUMBER})\s*({UNIT})?"
    rf"\s*(?:到|至|-|~|—|–)\s*({NUMBER})\s*({UNIT})(?![a-z])"
)
THRESHOLD = re.compile(
    TERM + rf"(?P<month>{MONTH})?\s*(?P<part>下限|上限|中点)?\s*"
    r"(?P<prefix>大于等于|小于等于|不低于|不超过|不高于|不少于|至少|至多|最多|高于|低于|超过|不足|大于|小于|>=|<=|≥|≤|>|<)?"
    rf"\s*[¥￥]?\s*(?P<number>{NUMBER})\s*(?P<unit>{UNIT})(?![a-z])\s*(?P<suffix>以上|以下|以内|起|\+)?"
)
EXPERIENCE = re.compile(
    r"(?<![\d.])(\d{1,2}(?:\.\d)?|[一二两三四五六七八九十])\s*年"
    r"(?:相关|全职|开发|行业)?(?:工作|从业)?经验(?!以上|以下|以内)"
)
UNSUPPORTED_UNITS = re.compile(
    r"年薪|年收入|每年|时薪|日薪|周薪|每天|每小时|税后|元[/每](?:时|日|年|小时|天)|(?:万|千|k|w|元)\s*/\s*(?:年|日|时|天)"
)


@dataclass(frozen=True)
class Salary:
    axis: str
    symbol: str
    value: int
    end: int | None = None

    @property
    def label(self):
        if self.end is not None:
            return f"月薪中点 {self.value:,}–{self.end:,} 元"
        if not self.symbol:
            return f"月薪区间包含 {self.value:,} 元"
        return f"月薪{self.axis} {self.symbol} {self.value:,} 元"

    def accepts(self, job):
        center = monthly(job)
        if center is None:
            return False
        if self.end is not None:
            return self.value <= center <= self.end
        if not self.symbol:
            return job["low"] <= self.value <= job["high"]
        observed = {"上限": job["high"], "下限": job["low"], "中点": center}[self.axis]
        return OPERATORS[self.symbol][0](observed, self.value)


def parse_amount(number, unit):
    result = Decimal(number) * UNITS[unit]
    if result != int(result) or not 1 <= result <= 10_000_000:
        raise ValueError("unsupported salary amount")
    return int(result)


def parse_filters(text):
    """Remove supported constraints. Reject contradictory or ambiguous leftover numbers."""
    if UNSUPPORTED_UNITS.search(text):
        return None
    # Bare four- to six-digit amounts require an explicit monthly pay label.
    text = re.sub(
        MONTH
        + r"(?:下限|上限|中点)?\s*(?:不低于|不超过|不高于|不少于|至少|至多|高于|低于|超过|>=|<=|≥|≤|>|<)?\s*"
        r"\d{4,6}(?![\d.]|\s*(?:万|千|元|k|w|年|岁))",
        lambda m: m[0] + "元",
        text,
    )
    salary = years = None
    try:
        if band := RANGE.search(text):
            lo = parse_amount(band[1], band[2] or band[4])
            hi = parse_amount(band[3], band[4])
            if lo > hi:
                return None
            salary = Salary("中点", "", lo, hi)
            text = text[: band.start()] + " " + text[band.end() :]
        elif match := THRESHOLD.search(text):
            data = match.groupdict()
            if data["prefix"] and data["suffix"] and SYMBOLS[data["prefix"]] != SYMBOLS[data["suffix"]]:
                return None
            op = SYMBOLS.get(data["prefix"] or data["suffix"], "")
            if data["part"] and not op:
                return None
            axis = data["part"] or ("上限" if op in ("≤", "<") else "下限")
            salary = Salary(axis, op, parse_amount(data["number"], data["unit"]))
            text = text[: match.start()] + " " + text[match.end() :]
        if match := EXPERIENCE.search(text):
            value = match[1].replace("两", "二")
            years = (
                float("一二三四五六七八九十".index(value) + 1)
                if value in "一二三四五六七八九十"
                else float(value)
            )
            if years > 60:
                return None
            text = text[: match.start()] + " " + text[match.end() :]
        if THRESHOLD.search(text) or EXPERIENCE.search(text):
            return None
    except ValueError:
        return None
    return text, salary, years


def accepts_years(experience, years):
    if experience["conflict"]:
        return False
    if experience["label"] == "经验不限":
        return True
    low, high = experience["minimum"], experience["maximum"]
    return (
        (low is not None or high is not None)
        and (low is None or low <= years)
        and (high is None or years <= high)
    )
