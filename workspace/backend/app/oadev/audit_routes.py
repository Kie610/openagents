"""Audit log reading (OAdev fork, prototype 6).

    GET /v1/projects/{id}/audit?network=&target_kind=&target_id=&actor=&action=&from=&to=&limit=&cursor=
    GET /v1/oadev/audit?network=&project=<id|none>&...same filters...

Newest first. Paging is a (created_at, id) cursor, not an offset: the log
only grows, so offsets would shift under the reader. `action` matches
exactly, or as a prefix when it ends with "." (e.g. "task."). `actor`
matches the label ("openagents:bit") or the ref (users.id / agent name).

Rights: a project's log = owner action (signed-in owner/admin, or bit);
the workspace-wide log = signed-in workspace admin, or bit (same line as
shared documents). There is no write or delete route: the log is
append-only, written only through app.oadev.audit.record().
"""

import base64
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.oadev import workitems as wi
from app.oadev.docs import SHARED_HINT, _shared_manager
from app.oadev.models import AuditLog
from app.oadev.projects_router import _get_project, _load_project, _load_view, router
from app.response import ResponseCode, json_response, success_response

DEFAULT_LIMIT, MAX_LIMIT = 100, 500


def parse_time(value: Optional[str]) -> Optional[datetime]:
    """ISO date or datetime → aware datetime (naive = UTC). Raises ValueError."""
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(v)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _encode_cursor(row: AuditLog) -> str:
    raw = f"{row.created_at.isoformat()}|{row.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode_cursor(value: str):
    pad = "=" * (-len(value) % 4)
    ts, rid = base64.urlsafe_b64decode(value + pad).decode().split("|", 1)
    return parse_time(ts), rid


def _out(r: AuditLog) -> dict:
    return {
        "id": r.id, "created_at": wi.iso(r.created_at), "project_id": r.project_id,
        "actor": {"kind": r.actor_kind, "ref": r.actor_ref, "label": r.actor_label},
        "on_behalf_of": r.on_behalf_of, "request_id": r.request_id, "action": r.action,
        "target": {"kind": r.target_kind, "id": r.target_id}, "diff": r.diff, "reason": r.reason,
        "event_id": r.event_id,
    }


def _page(db: Session, workspace_id, *, project_scope, target_kind, target_id, actor, action,
          start, end, limit, cursor):
    try:
        t_from, t_to = parse_time(start), parse_time(end)
        cur = _decode_cursor(cursor) if cursor else None
    except (ValueError, TypeError, UnicodeDecodeError):
        return json_response(ResponseCode.BAD_REQUEST, "from / to must be ISO dates; cursor must come from next_cursor")
    lim = DEFAULT_LIMIT if limit is None else max(1, min(int(limit), MAX_LIMIT))
    cond = [AuditLog.workspace_id == workspace_id]
    if project_scope == "none":
        cond.append(AuditLog.project_id.is_(None))
    elif project_scope:
        cond.append(AuditLog.project_id == project_scope)
    if target_kind:
        cond.append(AuditLog.target_kind == target_kind)
    if target_id:
        cond.append(AuditLog.target_id == target_id)
    if actor:
        cond.append(or_(AuditLog.actor_label == actor, AuditLog.actor_ref == actor))
    if action:
        cond.append(AuditLog.action.startswith(action, autoescape=True) if action.endswith(".")
                    else AuditLog.action == action)
    if t_from:
        cond.append(AuditLog.created_at >= t_from)
    if t_to:
        cond.append(AuditLog.created_at < t_to)
    if cur:
        ts, rid = cur
        cond.append(or_(AuditLog.created_at < ts, and_(AuditLog.created_at == ts, AuditLog.id < rid)))
    rows = db.execute(select(AuditLog).where(*cond)
                      .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(lim + 1)).scalars().all()
    more = len(rows) > lim
    rows = rows[:lim]
    return success_response({"entries": [_out(r) for r in rows],
                             "next_cursor": _encode_cursor(rows[-1]) if more and rows else None})


@router.get("/projects/{project_id}/audit")
def project_audit(
    project_id: str,
    network: str = Query(...),
    target_kind: Optional[str] = Query(None),
    target_id: Optional[str] = Query(None),
    actor: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    start: Optional[str] = Query(None, alias="from"),
    end: Optional[str] = Query(None, alias="to"),
    limit: Optional[int] = Query(None),
    cursor: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    return _page(db, ctx.workspace.id, project_scope=project.id, target_kind=target_kind, target_id=target_id,
                 actor=actor, action=action, start=start, end=end, limit=limit, cursor=cursor)


@router.get("/oadev/audit")
def workspace_audit(
    network: str = Query(...),
    project: Optional[str] = Query(None),  # project id | "none" (workspace-level rows) | omitted (all)
    target_kind: Optional[str] = Query(None),
    target_id: Optional[str] = Query(None),
    actor: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    start: Optional[str] = Query(None, alias="from"),
    end: Optional[str] = Query(None, alias="to"),
    limit: Optional[int] = Query(None),
    cursor: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or the proxy agent) can read the workspace audit log")
    scope = None
    if project == "none":
        scope = "none"
    elif project:
        p = _get_project(db, ctx, project)
        if p is None:
            return json_response(ResponseCode.NOT_FOUND, "Project not found")
        scope = p.id
    return _page(db, ctx.workspace.id, project_scope=scope, target_kind=target_kind, target_id=target_id,
                 actor=actor, action=action, start=start, end=end, limit=limit, cursor=cursor)


__all__ = ["parse_time", "SHARED_HINT"]
