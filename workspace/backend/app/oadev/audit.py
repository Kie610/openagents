"""Audit log: the one write path (OAdev fork, prototype 6).

    record(db, ctx, action, target_kind, target_id, *, project_id, diff, reason, event_id)

adds an AuditLog row to the session and **never commits**: the row lands in
the same transaction as the change it describes, so there is no change
without its record (and no record of a change that rolled back). Callers
record only after the change succeeded (a conditional UPDATE that matched
0 rows records nothing).

Where it is called (decision §9): inside the shared chokepoints first —
workitems.act (every assignment/task transition), workitems.claim
(reminders and escalations, before claim's own commit),
docrefs.drop_references and the docs routes — and in each remaining
mutating route. tests/test_oadev_audit.py enumerates every mutating fork
route and fails if one is not covered.

Diffs are {"field": [before, after]}. Long strings are cut to 500
characters with the original length kept; document bodies are never copied
(their version numbers are recorded instead; the bodies stay in
doc_versions).
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from app.oadev.models import AuditLog, _now

CLIP = 500
SYSTEM_REMINDERS = ("system", "reminders", "system:reminders")


def clip(value):
    """JSON-safe, size-bounded value for a diff."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and len(value) > CLIP:
        return {"text": value[:CLIP], "length": len(value)}
    if isinstance(value, (list, tuple)):
        return [clip(v) for v in value]
    if isinstance(value, dict):
        return {k: clip(v) for k, v in value.items()}
    return value


def changes(before: dict, after: dict) -> dict:
    """{"field": [before, after]} for the fields that differ (keys of `after`)."""
    out = {}
    for k, new in after.items():
        old = before.get(k)
        if old != new:
            out[k] = [clip(old), clip(new)]
    return out


def created(values: dict) -> dict:
    return {k: [None, clip(v)] for k, v in values.items() if v is not None}


def removed(values: dict) -> dict:
    return {k: [clip(v), None] for k, v in values.items() if v is not None}


def _actor(db: Session, ctx) -> tuple:
    v = ctx.viewer
    from app.oadev.principal_gate import current_principal  # prototype 12: which machine credential
    via = current_principal.get()
    suffix = f" (credential {via})" if via else ""
    if v.is_agent:
        return "agent", v.agent_name, v.label + suffix
    if v.machine:
        return "machine", via, v.label + suffix
    uid = None
    if v.email:
        uid = db.execute(select(User.id).where(User.email == v.email)).scalar_one_or_none()
    return "human", uid, v.label


def _request_id(db: Session, ctx) -> str:
    """One id per request (ctx): rows written by the same request share it."""
    info = db.info
    if info.get("oadev_audit_ctx") is not ctx:
        info["oadev_audit_ctx"] = ctx
        info["oadev_audit_rid"] = str(uuid.uuid4())
    return info["oadev_audit_rid"]


def record(db: Session, ctx, action: str, target_kind: str, target_id, *,
           project_id: Optional[str] = None, diff: Optional[dict] = None, reason: Optional[str] = None,
           event_id: Optional[str] = None, workspace_id: Optional[str] = None, actor: Optional[tuple] = None,
           request_id: Optional[str] = None) -> AuditLog:
    """Stage one audit row (no commit). `ctx` may be None for system actors,
    then pass workspace_id and actor=(kind, ref, label)."""
    if actor is None:
        actor = _actor(db, ctx)
    if workspace_id is None:
        workspace_id = ctx.workspace.id
    if request_id is None and ctx is not None:
        request_id = _request_id(db, ctx)
    kind, ref, label = actor
    row = AuditLog(
        workspace_id=str(workspace_id), project_id=str(project_id) if project_id else None,
        actor_kind=kind, actor_ref=str(ref) if ref is not None else None, actor_label=label,
        request_id=request_id, action=action, target_kind=target_kind,
        target_id=str(target_id) if target_id is not None else None,
        diff=diff or None, reason=(reason[:CLIP] if reason else None), event_id=event_id, created_at=_now(),
    )
    db.add(row)
    from app.oadev.changes import queue  # prototype 13: oadev.changed after commit
    queue(db, workspace_id, target_kind, target_id, project_id, action)
    return row
