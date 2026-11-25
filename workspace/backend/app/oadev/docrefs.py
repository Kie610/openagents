"""Document references: the generic 'from' side (OAdev fork, prototype 5).

from_kind is one of project / task / assignment / doc / channel (CHECK in
the DB). There is no FK on from_id, so this module is what keeps it honest:
resolve_from() checks a 'from' exists in the caller's workspace (used when a
reference is created, and to mark vanished ones `missing` in referrers),
and drop_references() is called by the fork's own delete routes.

Kept free of router imports so tasks.py / assignments.py can use it.
"""

import uuid
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Channel
from app.oadev import audit
from app.oadev.models import Doc, DocReference, Project, ProjectAssignment, ProjectTask
from app.services.access_model import can_view_channel

RELATIONS = ("reference", "handoff_input", "deliverable")  # allow-list in the app, so new relations need no migration


def _uuid_ok(value) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def drop_references(db: Session, ctx, from_kind: str, from_id: str, project_id=None) -> int:
    """Remove every reference made *by* this item (its own delete route calls
    this) and audit each one (prototype 6). Returns how many went."""
    rows = db.execute(select(DocReference).where(DocReference.from_kind == from_kind,
                                                 DocReference.from_id == str(from_id))).scalars().all()
    for r in rows:
        audit.record(db, ctx, "docref.drop", "doc_reference", r.id, project_id=project_id,
                     diff=audit.removed({"from_kind": r.from_kind, "from_id": r.from_id,
                                         "to_doc_id": r.to_doc_id, "relation": r.relation}),
                     reason=f"{from_kind} removed")
    if rows:
        db.execute(delete(DocReference).where(DocReference.from_kind == from_kind,
                                              DocReference.from_id == str(from_id)))
    return len(rows)


def resolve_from(db: Session, ctx, from_kind: str, from_id: str) -> Optional[dict]:
    """→ {kind, id, label, project_id, status, hidden?} or None if it does not
    exist in this workspace. Channels the caller cannot see come back hidden
    (no name), so a reference never leaks a private channel's name."""
    if not _uuid_ok(from_id):
        return None
    wid = ctx.workspace.id
    if from_kind == "project":
        p = db.execute(select(Project).where(Project.id == from_id, Project.workspace_id == wid)).scalar_one_or_none()
        return p and {"kind": "project", "id": p.id, "label": p.name, "project_id": p.id, "status": p.status}
    if from_kind in ("task", "assignment"):
        model = ProjectTask if from_kind == "task" else ProjectAssignment
        row = db.execute(
            select(model).join(Project, Project.id == model.project_id)
            .where(model.id == from_id, Project.workspace_id == wid)
        ).scalar_one_or_none()
        if row is None:
            return None
        label = row.title if from_kind == "task" else row.phase
        return {"kind": from_kind, "id": row.id, "label": label, "project_id": row.project_id, "status": row.status}
    if from_kind == "doc":
        d = db.execute(select(Doc).where(Doc.id == from_id, Doc.workspace_id == wid)).scalar_one_or_none()
        return d and {"kind": "doc", "id": d.id, "label": d.title, "project_id": d.project_id, "status": d.status}
    if from_kind == "channel":
        ch = db.execute(select(Channel).where(Channel.id == from_id, Channel.workspace_id == wid,
                                              Channel.status != "deleted")).scalar_one_or_none()
        if ch is None:
            return None
        if not can_view_channel(db, ctx.wid, ctx.viewer, ch):
            return {"kind": "channel", "id": ch.id, "label": None, "project_id": None, "status": None, "hidden": True}
        return {"kind": "channel", "id": ch.id, "label": ch.name, "project_id": None, "status": ch.status}
    return None
