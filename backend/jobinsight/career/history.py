"""Account-scoped retirement of saved assessments and learning plans."""

from typing import Literal

from fastapi import Depends, Header, Response

from .store import Problem, digest, encode

Scope = Literal["assessment", "plan"]


def linked(db, owner, kind, record_id):
    current = db.execute(
        "SELECT id,version FROM records WHERE owner=? AND kind=? AND id=?", (owner, kind, record_id)
    ).fetchone()
    if not current:
        raise Problem(404, "not_found")
    if kind == "assessment":
        plans = db.execute(
            """SELECT id,version FROM records
            WHERE owner=? AND kind='plan' AND json_extract(body,'$.assessmentId')=? ORDER BY id""",
            (owner, record_id),
        ).fetchall()
    else:
        plans = [current]
    revisions = []
    for plan in plans:
        revisions.extend(
            db.execute(
                "SELECT id,version FROM records WHERE owner=? AND kind=? ORDER BY id",
                (owner, "revision:" + plan["id"]),
            )
        )
    rows = ([current] if kind == "assessment" else []) + plans + revisions
    token = digest(encode([(row["id"], row["version"]) for row in rows]))
    return rows, dict(
        assessments=int(kind == "assessment"), plans=len(plans), revisions=len(revisions), token=token
    )


def install(router, store):
    auth = Depends(store.owner)

    @router.get("/career-records/{kind}/{record_id}/removal")
    def preview(kind: Scope, record_id: str, owner: str = auth):
        with store.private.connect() as db:
            db.execute("BEGIN")
            return linked(db, owner, kind, record_id)[1]

    @router.delete("/career-records/{kind}/{record_id}", status_code=204)
    def remove(
        kind: Scope, record_id: str, owner: str = auth, if_match: str = Header(default="", alias="If-Match")
    ):
        with store.private.connect() as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            rows, impact = linked(db, owner, kind, record_id)
            if if_match != '"' + impact["token"] + '"':
                raise Problem(409, "records_changed")
            db.executemany("DELETE FROM records WHERE owner=? AND id=?", [(owner, row["id"]) for row in rows])
        return Response(status_code=204)
