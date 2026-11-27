"""State-change events for the new UI (OAdev fork, prototype 13 §4).

Every oadev write goes through audit.record (prototype 6), which calls queue()
here. The changes wait in session.info and are published only after the
transaction commits (after_rollback drops them), as a light event on the
workspace's SSE feed:

    {"type": "oadev.changed", "id": "oadev:<uuid>", "target": "oadev/<kind>",
     "visibility": "workspace", "kind", "target_id", "project_id", "action", "timestamp"}

Not persisted (no events row), not through the Mod pipeline (no routing), no
content — a client re-reads what it needs, and its permissions apply then.

The SSE feed needs Redis (cache.publish_event / subscribe_events are no-ops
without REDIS_URL). For stacks without it, the same changes can be polled:

    GET /v1/oadev/changes?network=&since=<iso>&limit=   (from the audit log)
"""

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
_KEY = "oadev_changes"


def queue(session: Session, workspace_id, kind: str, target_id, project_id=None, action: Optional[str] = None) -> None:
    if session is None or not workspace_id:
        return
    pending = session.info.setdefault(_KEY, {})
    pending[(str(workspace_id), kind, str(target_id) if target_id is not None else None)] = {
        "project_id": str(project_id) if project_id else None, "action": action}


def _publish(changes: dict) -> None:
    from app import cache
    for (wid, kind, target_id), extra in changes.items():
        data = {"type": "oadev.changed", "id": f"oadev:{uuid.uuid4().hex}", "target": f"oadev/{kind}",
                "visibility": "workspace", "network": wid, "kind": kind, "target_id": target_id,
                "project_id": extra["project_id"], "action": extra["action"], "timestamp": int(time.time() * 1000)}
        try:
            cache.publish_event(f"ws:{wid}:events", json.dumps(data).encode())
        except Exception:  # noqa: BLE001 — best effort; the write already succeeded
            logger.warning("oadev.changed: publish failed for %s %s", kind, target_id, exc_info=True)


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    changes = session.info.pop(_KEY, None)
    if changes:
        _publish(changes)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop(_KEY, None)


def _register_routes():
    from fastapi import Depends, Header, Query
    from sqlalchemy import select

    from app.database import get_db
    from app.oadev.models import AuditLog
    from app.oadev.projects_router import _load_view, router
    from app.response import ResponseCode, json_response, success_response

    @router.get("/oadev/changes")
    def list_changes(network: str = Query(...), since: Optional[str] = Query(None), limit: int = Query(200, ge=1, le=1000),
                     db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
        """The polling twin of oadev.changed: what changed after `since` (exclusive), oldest first."""
        ctx, err = _load_view(db, network, x_workspace_token, authorization)
        if err:
            return err
        q = select(AuditLog.target_kind, AuditLog.target_id, AuditLog.project_id, AuditLog.action, AuditLog.created_at) \
            .where(AuditLog.workspace_id == ctx.workspace.id)
        if since:
            try:
                ts = datetime.fromisoformat(since.replace("Z", "+00:00"))
            except ValueError:
                return json_response(ResponseCode.BAD_REQUEST, "since must be an ISO time")
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            q = q.where(AuditLog.created_at > ts)
        rows = db.execute(q.order_by(AuditLog.created_at, AuditLog.id).limit(limit)).all()
        out = [{"kind": k, "target_id": t, "project_id": p, "action": a, "at": c.isoformat() if c else None}
               for k, t, p, a, c in rows]
        return success_response({"changes": out, "cursor": out[-1]["at"] if out else since})


_register_routes()
