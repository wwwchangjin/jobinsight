import json
import re
import secrets
import sqlite3
import time
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends
from pydantic import Field, model_validator

from .market import clean_skills
from .store import Payload, Problem, Store, authorization_header, digest, encode, now, password_hash, uid

Name = Annotated[str, Field(min_length=1, max_length=100)]
Skill = Annotated[str, Field(min_length=1, max_length=160)]
Tags = Annotated[list[Skill], Field(max_length=30)]
TTL = 86400


class Login(Payload):
    model_config = {"str_strip_whitespace": False}
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)


class Register(Login):
    displayName: Name


class Personal(Payload):
    displayName: Name
    gender: Literal["MALE", "FEMALE", "OTHER", "PREFER_NOT_TO_SAY", ""] | None = None
    phone: str | None = Field(default=None, max_length=24, pattern=r"^(\+?[0-9 ()-]{6,24})?$")


class Skills(Payload):
    skills: list[Skill] = Field(max_length=200)


class Profile(Payload):
    educationLevel: Name | None = None
    educationMajor: Name | None = None
    experienceBand: Name | None = None
    salaryBand: Name | None = None
    preferredCities: Tags = []
    targetRoles: Tags = []
    preferredIndustries: Tags = []


class Experience(Payload):
    type: Literal["CERTIFICATE", "INTERNSHIP", "PROJECT"]
    title: str = Field(min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=200)
    roleTitle: str | None = Field(default=None, max_length=160)
    industry: str | None = Field(default=None, max_length=100)
    startDate: date | None = None
    endDate: date | None = None
    current: bool = False
    description: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def dates(self):
        if self.endDate and (self.current or (self.startDate and self.startDate > self.endDate)):
            raise ValueError("invalid date range")
        return self


def public_user(row):
    phone = row["phone"]
    return dict(id=row["id"], email=row["email"], displayName=row["name"], gender=row["gender"],
                phoneMasked="****" + phone[-4:] if phone else None,
                createdAt=row["created"], updatedAt=row["updated"])


PRIVATE = re.compile(
    r"(?i)https?://\S+|(?<![\w.+-])[\w.+-]{1,128}@[\w.-]{1,255}|(?<![a-z0-9])sk-[\w-]{6,}|"
    r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d(?:[ -]?\d){8}(?!\d)|"
    r"(?:bearer|password|api[_-]?key|token)\s*[:=]\s*[^\s,;]+"
)


def _redact(value):
    if isinstance(value, str):
        return PRIVATE.sub("〔已隐藏〕", value)
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    return value


def career_context(store, owner):
    account = store.account(owner)
    profile = json.loads(account["profile"])
    profile.pop("updatedAt", None)
    items = store.page(owner, "experience", 30, 0)["items"]
    experiences = [{**{k: v for k, v in item.items() if k in Experience.model_fields},
                    "description": (item.get("description") or "")[:1200]} for item in items]
    return dict(
        profile=_redact(profile),
        skills=_redact(json.loads(account["skills"])),
        experiences=_redact(experiences),
    )


def options(store):
    def choices(values):
        return [dict(value=key, label=label) for key, label in values.items()]

    def grouped(field):
        with store.catalog.connect() as db:
            rows = db.execute(f"""SELECT j.{field}, COUNT(*) FROM jobs j
                JOIN data_sources ds ON ds.name=j.source WHERE ds.display_allowed=1
                AND TRIM(j.{field})<>'' GROUP BY j.{field} ORDER BY 2 DESC,1 LIMIT 500""")
            return [dict(key=name, label=name, jobCount=count) for name, count in rows]

    return dict(
        educationLevels=choices(dict(HIGH_SCHOOL_OR_BELOW="高中及以下", ASSOCIATE="大专",
                                     BACHELOR="本科", MASTER="硕士", DOCTOR="博士", OTHER="其他")),
        majors="计算机科学与技术 软件工程 信息系统 数据科学 人工智能 数学 统计学 工商管理 金融 会计 经济学 市场营销 人力资源 机械工程 电气工程 工业设计 视觉设计 传媒 教育 物流 法学 英语".split(),
        experienceBands=choices(dict(STUDENT_OR_GRADUATE="在校生或应届生", Y1_3="1–3 年",
                                     Y3_5="3–5 年", Y5_10="5–10 年", Y10_PLUS="10 年以上")),
        salaryBands=choices({"NEGOTIABLE": "面议", "BELOW_5K": "5K 以下", "5K_10K": "5–10K",
                             "10K_15K": "10–15K", "15K_20K": "15–20K", "20K_30K": "20–30K",
                             "30K_50K": "30–50K", "ABOVE_50K": "50K 以上"}),
        cities=grouped("city"), industries=grouped("industry"), roles=grouped("job_title"))


def install(router, store: Store):
    auth = Depends(store.owner)

    @router.post("/auth/register", status_code=201)
    def register(data: Register):
        if not data.displayName.strip():
            raise Problem(422, "unprocessable_request")
        salt, user_id, stamp = secrets.token_bytes(16), uid(), now()
        try:
            with store.private.connect() as db:
                db.execute("INSERT INTO accounts(id,email,name,salt,password_hash,created,updated) "
                           "VALUES(?,?,?,?,?,?,?)", (user_id, data.email.casefold(), data.displayName.strip(),
                           salt, password_hash(data.password, salt), stamp, stamp))
        except sqlite3.IntegrityError:
            raise Problem(409, "conflict") from None
        return public_user(store.account(user_id))

    @router.post("/auth/login")
    def login(data: Login):
        with store.private.connect() as db:
            row = db.execute("SELECT * FROM accounts WHERE email=?", (data.email.casefold(),)).fetchone()
            actual = password_hash(data.password, row["salt"] if row else bytes(16))
            if not row or not secrets.compare_digest(actual, row["password_hash"]):
                raise Problem(401, "unauthorized")
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), row["id"], int(time.time()) + TTL))
        return dict(accessToken=token, tokenType="Bearer", expiresIn=TTL, user=public_user(row))

    @router.post("/auth/logout", status_code=204)
    def logout(owner: str = auth, authorization: str = Depends(authorization_header)):
        with store.private.connect() as db:
            db.execute("DELETE FROM sessions WHERE owner=? AND digest=?",
                       (owner, digest(authorization.partition(" ")[2])))

    @router.get("/users/me")
    def me(owner: str = auth):
        return public_user(store.account(owner))

    @router.put("/users/me")
    def save_me(data: Personal, owner: str = auth):
        if data.phone and len(re.sub(r"\D", "", data.phone)) < 6:
            raise Problem(422, "unprocessable_request")
        with store.private.connect() as db:
            db.execute("UPDATE accounts SET name=?, gender=?, phone=COALESCE(?,phone), updated=? WHERE id=?",
                       (data.displayName, data.gender or None, data.phone, now(), owner))
        return me(owner)

    @router.get("/profile/options")
    def profile_options(owner: str = auth):
        return options(store)

    @router.get("/profile")
    def profile(owner: str = auth):
        return {**Profile().model_dump(), "updatedAt": None, **json.loads(store.account(owner)["profile"])}

    @router.put("/profile")
    def save_profile(data: Profile, owner: str = auth):
        value = dict(**data.model_dump(), updatedAt=now())
        with store.private.connect() as db:
            db.execute("UPDATE accounts SET profile=? WHERE id=?", (encode(value), owner))
            db.execute("DELETE FROM profile_vectors WHERE owner=?", (owner,))
        return value

    @router.get("/profile/skills")
    def skills(owner: str = auth):
        return dict(skills=json.loads(store.account(owner)["skills"]))

    @router.put("/profile/skills")
    def save_skills(data: Skills, owner: str = auth):
        values = clean_skills(data.skills)
        with store.private.connect() as db:
            db.execute("UPDATE accounts SET skills=? WHERE id=?", (encode(values), owner))
            db.execute("DELETE FROM profile_vectors WHERE owner=?", (owner,))
        return dict(skills=values)

    @router.get("/profile/experiences")
    def experiences(owner: str = auth):
        return store.page(owner, "experience", -1, 0)["items"]

    @router.post("/profile/experiences", status_code=201)
    def add_experience(data: Experience, owner: str = auth):
        stamp = now()
        item = dict(id=uid(), createdAt=stamp, updatedAt=stamp, **data.model_dump(mode="json"))
        with store.private.connect() as db:
            store.insert(db, owner, "experience", item)
            db.execute("DELETE FROM profile_vectors WHERE owner=?", (owner,))
        return item

    @router.put("/profile/experiences/{record_id}")
    def update_experience(record_id: str, data: Experience, owner: str = auth):
        item, version = store.read(owner, "experience", record_id)
        item.update(**data.model_dump(mode="json"), updatedAt=now())
        with store.private.connect() as db:
            store.replace(db, owner, "experience", item, version)
            db.execute("DELETE FROM profile_vectors WHERE owner=?", (owner,))
        return item

    @router.delete("/profile/experiences/{record_id}", status_code=204)
    def delete_experience(record_id: str, owner: str = auth):
        with store.private.connect() as db:
            if not db.execute("DELETE FROM records WHERE owner=? AND kind='experience' AND id=?",
                              (owner, record_id)).rowcount:
                raise Problem(404, "not_found")
            db.execute("DELETE FROM profile_vectors WHERE owner=?", (owner,))
