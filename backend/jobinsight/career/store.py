"""Private application state, isolated from the recruitment pipeline and exports."""

import hashlib
import json
import time
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import Depends, Request
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict

from jobinsight.db import Database


# Keep token validation in Store.owner. The HTTPBearer dependency tells OpenAPI
# to send Authorization via its security scheme, not a regular header parameter.
_session = HTTPBearer(auto_error=False, description="登录后填写 /api/auth/login 返回的 accessToken。")


def authorization_header(request: Request, _credentials=Depends(_session)) -> str:
    return request.headers.get("Authorization", "")


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Problem(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return str(uuid4())


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    salt BLOB NOT NULL, password_hash BLOB NOT NULL, gender TEXT, phone TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL, skills TEXT NOT NULL DEFAULT '[]',
    profile TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL, created TEXT NOT NULL, body TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS history ON records(owner,kind,created DESC);
CREATE TABLE IF NOT EXISTS job_vectors (
    source TEXT NOT NULL, job TEXT NOT NULL, fingerprint TEXT NOT NULL, vector TEXT NOT NULL,
    PRIMARY KEY(source,job)
);
CREATE TABLE IF NOT EXISTS evidence_reviews (
    owner TEXT NOT NULL REFERENCES accounts(id), evidence TEXT NOT NULL,
    decision TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY(owner,evidence)
);
CREATE TABLE IF NOT EXISTS profile_vectors (
    owner TEXT PRIMARY KEY REFERENCES accounts(id), vectors TEXT NOT NULL, updated TEXT NOT NULL
);
"""


class Store:
    def __init__(self, catalog: Database):
        self.catalog = catalog
        self.private = Database(catalog.path.with_suffix(".career.db"))
        with self.private.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

    def owner(self, authorization: str = Depends(authorization_header)) -> str:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            with self.private.connect() as db:
                row = db.execute(
                    "SELECT owner FROM sessions WHERE digest=? AND expires>?", (digest(token), time.time())
                ).fetchone()
                if row:
                    return row[0]
        raise Problem(401, "unauthorized")

    def account(self, owner):
        with self.private.connect() as db:
            return db.execute("SELECT * FROM accounts WHERE id=?", (owner,)).fetchone()

    def read(self, owner, kind, record_id):
        with self.private.connect() as db:
            row = db.execute(
                "SELECT body,version FROM records WHERE owner=? AND kind=? AND id=?", (owner, kind, record_id)
            ).fetchone()
        if not row:
            raise Problem(404, "not_found")
        return json.loads(row[0]), row[1]

    def page(self, owner, kind, limit, offset):
        with self.private.connect() as db:
            total = db.execute(
                "SELECT COUNT(*) FROM records WHERE owner=? AND kind=?", (owner, kind)
            ).fetchone()[0]
            rows = db.execute(
                "SELECT body FROM records WHERE owner=? AND kind=? "
                "ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?",
                (owner, kind, limit, offset),
            ).fetchall()
        return dict(total=total, items=[json.loads(row[0]) for row in rows], limit=limit, offset=offset)

    @staticmethod
    def insert(db, owner, kind, body):
        if kind == "plan":
            # An assessment may have been removed while the user waited for an AI response.
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM records WHERE owner=? AND id=? AND kind='assessment'",
                (owner, body["assessmentId"]),
            ).fetchone():
                raise Problem(409, "records_changed")
        db.execute(
            "INSERT INTO records(id,owner,kind,created,body) VALUES(?,?,?,?,?)",
            (body["id"], owner, kind, now(), encode(body)),
        )

    @staticmethod
    def replace(db, owner, kind, body, version):
        changed = db.execute(
            "UPDATE records SET body=?, version=version+1 WHERE owner=? AND kind=? AND id=? AND version=?",
            (encode(body), owner, kind, body["id"], version),
        )
        if not changed.rowcount:
            raise Problem(409, "conflict")
