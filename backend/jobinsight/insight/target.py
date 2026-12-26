"""Extract an optional personal job target without adding it to the market corpus."""

import re
import unicodedata
from typing import Literal

from pydantic import Field, field_validator

from jobinsight.career.store import Payload, Problem, digest
from jobinsight.quality.jd_cleaning import clean_jd_text
from jobinsight.skill_keys import canonical

SOURCE = "personal_target"
SOFT = {
    "团队协作",
    "组织协调",
    "表达能力",
    "沟通能力",
    "问题解决",
    "学习能力",
    "责任心",
    "跨部门协作",
    "逻辑思维",
    "抗压能力",
    "沟通表达能力",
    "沟通协调",
    "自我驱动",
    "执行力",
}
OPEN = "未标注"
EXPERIENCE = r"^(?:经验不限|未标注|在校 / 应届|\d{1,2} 年(?:以上|以内)|\d{1,2}–\d{1,2} 年)$"


def safe_label(value):
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if not value or re.search(
        r"@|[<>]|(?:\d[ -]?){7}|(?:https?|file|javascript|data):|"
        r"(?:密码|微信|手机|邮箱|电话|QQ)(?:号|号码)?\s*[:：]?\s*[a-z0-9_-]{3,}|\bsk-[a-z0-9-]{6,}",
        value,
        re.I,
    ):
        raise ValueError("Use a name without contact details or web addresses.")
    return value


class TargetText(Payload):
    text: str = Field(min_length=1, max_length=16000)


class Requirement(Payload):
    name: str = Field(min_length=1, max_length=100)
    type: Literal["professional", "soft"]

    _label = field_validator("name")(safe_label)


class PersonalTarget(Payload):
    title: str = Field(min_length=1, max_length=100)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    education: Literal["未标注", "学历不限", "高中", "中专", "大专", "本科", "硕士", "博士"] = OPEN
    experience: str = Field(default=OPEN, pattern=EXPERIENCE)
    skills: list[Requirement] = Field(min_length=1, max_length=60)

    @field_validator("title", "category")
    @classmethod
    def name_only(cls, text):
        return safe_label(text) if text is not None else None

    def job(self):
        from .evidence import experience

        unique = {}
        for skill in self.skills:
            key = canonical(skill.name)
            unique.setdefault(key, dict(canonicalKey=key, name=skill.name, type=skill.type, weight=None))
        conditions = experience("应届" if self.experience == "在校 / 应届" else self.experience)
        if (
            conditions["minimum"] is not None
            and conditions["maximum"] is not None
            and conditions["minimum"] > conditions["maximum"]
        ):
            raise Problem(422, "invalid_target")
        return dict(
            id="mine-" + digest(self.model_dump_json())[:20],
            source=SOURCE,
            title=self.title,
            company=None,
            industry=None,
            category=self.category,
            city=None,
            salary=None,
            period=None,
            education=self.education,
            educationConflict=False,
            listedEducation=None,
            jdEducation=None,
            experience=conditions,
            description="",
            skills=list(unique.values()),
            detailStatus="personal",
        )


def terms(text):
    """Split only at clause boundaries. A list of skills shares its qualifier."""
    for clause in re.split(r"[,;。!?\n]|但是|此外|但需|并需", text):
        if not clause.strip():
            continue
        if re.search(
            r"不(?:需要?|要求|涉及|使用|必|用)|无需(?:掌握|具备|熟悉|会用|使用)?(?!经验)|"
            r"无须|不作要求|不强求|无硬性要求|not required|no need",
            clause,
            re.I,
        ):
            continue
        optional = bool(
            re.search(r"优先|加分|最好|非必须|可选|更佳|preferred|nice to have|a plus", clause, re.I)
        )
        yield clause.strip(), optional


def conditions(text):
    from .evidence import experience

    degree = re.search(r"学历不限|不限学历|不限制学历|博士|硕士|研究生|本科|学士|大专|专科|中专|高中", text)
    labels = {
        "不限学历": "学历不限",
        "不限制学历": "学历不限",
        "专科": "大专",
        "学士": "本科",
        "研究生": "硕士",
    }
    level = labels.get(degree[0], degree[0]) if degree else OPEN
    match = re.search(
        r"经验不限|不限经验|无经验要求|无需经验|经验无要求|应届(?:生|毕业生)?|在校生|"
        r"(?<![\d.])\d{1,2}\s*(?:(?:-|~|至|到|—|–)\s*\d{1,2}\s*)?年"
        r"(?:以上|以内|以下)?(?=[^,;\n。]{0,12}(?:经验|经历|工作))",
        text,
    )
    value = match[0] if match else ""
    if value in ("不限经验", "经验无要求"):
        value = "经验不限"
    return level, experience(value)["label"]


def prepare(jobs):
    """Reuse the same normalized vocabulary for every document of one batch."""
    from .resume import lexicon

    names, lookup, pattern = lexicon(jobs)
    compact = {k.replace(" ", ""): key for k, key in lookup.items()}
    kinds = {s["canonicalKey"]: s["type"] for job in jobs for s in job["skills"]}
    return names, lookup, pattern, compact, kinds


def preview(data, jobs):
    """Return short redacted snippets for review. No full posting is persisted."""
    from .evidence import redact

    text = redact(clean_jd_text(data.text).cleaned_jd or "")
    if not text:
        raise Problem(422, "invalid_target")
    return extract(text, prepare(jobs))


def extract(text, vocabulary, *, snippets=True):
    from .evidence import excerpt

    names, lookup, pattern, compact, kinds = vocabulary
    found = {}
    for clause, optional in terms(text):
        for token in pattern.finditer(clause):
            term = token[0].casefold()
            key = lookup.get(term) or compact.get(re.sub(r"\s", "", term))
            if not key or (key in found and (not found[key]["optional"] or optional)):
                continue
            kind = kinds.get(key, "soft" if key in SOFT else "professional")
            found[key] = dict(
                name=names[key],
                key=key,
                type=kind,
                optional=optional,
                quote=excerpt(clause, [token[0]], 95) if snippets else "",
            )
    education, years = conditions(text)
    return dict(
        skills=list(found.values())[:60], education=education, experience=years, truncated=len(found) > 60
    )
