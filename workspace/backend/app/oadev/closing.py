"""Closing a project and looking back on it (OAdev fork, U9 A-1).

    POST /v1/projects/{pid}/close   {network, note?}   archive: read-only channels, out of the rail / overview / inbox
    POST /v1/projects/{pid}/reopen  {network}          back to active; the channels the close archived come back
    GET  /v1/projects/{pid}/retrospective?network=     the automatic summary + the optional memo (a document)

Closing is allowed with unfinished tasks (the response counts them so the
screen can warn); nothing is cancelled. Who may: the project's managers
(workitems.can_manage). The memo is an ordinary project document tagged
"retrospective", so it has versions and the usual 409 on a stale save.
Posting into a closed project's channels is refused by `refuse_closed_post`,
which workspace_mod calls (people and agents; system notices pass).
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.models import (
    UNFINISHED, AuditLog, Doc, DocReference, Project, ProjectAssignment, ProjectChannel, ProjectMember, ProjectTask,
)
from app.oadev.projects_router import _load_project, _touch, router
from app.response import ResponseCode, json_response, success_response

RETRO_TAG = "retrospective"
NOTABLE = ("project.create", "project.close", "project.reopen", "task.create", "task.complete",
           "task.decompose.create", "task.verify.accepted", "task.verify.returned", "task.final_check.approved",
           "task.final_check.rejected", "workflow.run.start", "approval.synced", "task.close")


class CloseBody(BaseModel):
    network: str
    note: Optional[str] = None


class ReopenBody(BaseModel):
    network: str


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.isoformat()


def _channels(db: Session, project: Project) -> list:
    return db.execute(select(Channel).join(ProjectChannel, ProjectChannel.channel_id == Channel.id)
                      .where(ProjectChannel.project_id == project.id, Channel.status != "deleted")).scalars().all()


def closed_project_of(db: Session, channel) -> Optional[Project]:
    """The closed project a channel belongs to (a thread follows its parent), or None."""
    if channel is None:
        return None
    from app.oadev.threadlinks import parent_of
    ch = parent_of(db, channel) or channel
    return db.execute(select(Project).join(ProjectChannel, ProjectChannel.project_id == Project.id)
                      .where(ProjectChannel.channel_id == ch.id, Project.status == "archived")).scalars().first()


def refuse_closed_post(db: Session, channel, source: str) -> Optional[str]:
    """workspace_mod hook: a reason to refuse this post, or None. System notices are let through."""
    if not source or source.startswith("system:"):
        return None
    return "project_closed" if closed_project_of(db, channel) is not None else None


@router.post("/projects/{project_id}/close")
def close_project(project_id: str, body: CloseBody, db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    if project.status == "archived":
        return json_response(ResponseCode.CONFLICT, "The project is already closed")
    open_tasks = db.execute(select(func.count(ProjectTask.id)).where(
        ProjectTask.project_id == project.id, ProjectTask.status.in_(UNFINISHED))).scalar_one()
    # Kie 2026-12-01: work waiting for its approval / verification is not finished either
    from app.oadev import workstate
    done = db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id, ProjectTask.status == "done")).scalars().all()
    open_tasks += sum(1 for v in workstate.states(db, done).values() if v["work_state"] in workstate.AWAITING)
    # N3 (N-b): #通知 carries closing by default — posted before its channels are archived
    from app.oadev import delivery
    note = wi.clean_note(body.note)
    delivery.post_notice(db, ctx.workspace, project, "closing",
                         f"【閉じました】プロジェクト「{project.name}」を {ctx.viewer.email or ctx.viewer.label} が閉じました"
                         + (f"（メモ: {note}）" if note else ""), {"kind": "project_closed", "project_id": project.id})
    archived = []
    for ch in _channels(db, project):
        if ch.status == "active":
            ch.status = "archived"
            archived.append(ch.name)
    project.status = "archived"
    audit.record(db, ctx, "project.close", "project", project.id, project_id=project.id,
                 diff={"status": ["active", "archived"], "archived_channels": [None, archived],
                       "open_tasks": [None, open_tasks]},
                 reason=wi.clean_note(body.note))
    from app.oadev import infonotes
    infonotes.project_closed(db, ctx, project, note=wi.clean_note(body.note))   # N2: its people hear it
    _touch(project)
    db.commit()
    return success_response({"project": {"id": project.id, "status": project.status}, "open_tasks": open_tasks,
                             "archived_channels": len(archived)})


@router.post("/projects/{project_id}/reopen")
def reopen_project(project_id: str, body: ReopenBody, db: Session = Depends(get_db),
                   x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    if project.status != "archived":
        return json_response(ResponseCode.CONFLICT, "The project is not closed")
    last = db.execute(select(AuditLog).where(AuditLog.project_id == project.id, AuditLog.action == "project.close")
                      .order_by(AuditLog.created_at.desc())).scalars().first()
    names = set(((last.diff or {}).get("archived_channels") or [None, []])[1] or []) if last else set()
    restored = []
    for ch in _channels(db, project):
        if ch.status == "archived" and ch.name in names:
            ch.status = "active"
            restored.append(ch.name)
    project.status = "active"
    audit.record(db, ctx, "project.reopen", "project", project.id, project_id=project.id,
                 diff={"status": ["archived", "active"], "restored_channels": [None, restored]})
    from app.oadev import infonotes
    infonotes.project_closed(db, ctx, project, reopened=True)
    _touch(project)
    db.commit()
    from app.oadev import delivery
    delivery.post_notice(db, ctx.workspace, project, "closing",
                         f"【再開しました】プロジェクト「{project.name}」を {ctx.viewer.email or ctx.viewer.label} が再開しました",
                         {"kind": "project_reopened", "project_id": project.id})
    return success_response({"project": {"id": project.id, "status": project.status}, "restored_channels": len(restored)})


def _hours(a, b) -> Optional[float]:
    if a is None or b is None:
        return None
    a = a if a.tzinfo else a.replace(tzinfo=timezone.utc)
    b = b if b.tzinfo else b.replace(tzinfo=timezone.utc)
    return round((b - a).total_seconds() / 3600, 4)


@router.get("/projects/{project_id}/retrospective")
def retrospective(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    from app.oadev.metrics import compute
    now = datetime.now(timezone.utc)
    closed = db.execute(select(AuditLog).where(AuditLog.project_id == project.id, AuditLog.action == "project.close")
                        .order_by(AuditLog.created_at.desc())).scalars().first() if project.status == "archived" else None
    start = project.created_at if project.created_at.tzinfo else project.created_at.replace(tzinfo=timezone.utc)
    end = closed.created_at if closed else now
    days = max(1, min(366, (end.date() - start.date()).days + 1))
    m = compute(db, project, days, now=end)

    tasks = db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id)).scalars().all()
    by_status = {}
    for t in tasks:
        by_status[t.status] = by_status.get(t.status, 0) + 1

    phases = []
    for a, mem in db.execute(select(ProjectAssignment, ProjectMember).join(ProjectMember, ProjectMember.id == ProjectAssignment.member_id)
                             .where(ProjectAssignment.project_id == project.id)).all():
        in_phase = [t for t in tasks if t.phase == a.phase]
        done = [t for t in in_phase if t.status == "done"]
        spans = [h for h in (_hours(t.started_at, t.completed_at) for t in done) if h is not None]
        phases.append({"phase": a.phase, "assignee": wi.assignee_fields(mem, *_member_names(db, mem)), "status": a.status,
                       "tasks": len(in_phase), "done": len(done), "work_hours": round(sum(spans), 4) if spans else None})

    deliverables = []
    task_titles = {t.id: t.title for t in tasks}
    for ref, doc in db.execute(select(DocReference, Doc).join(Doc, Doc.id == DocReference.to_doc_id)
                               .where(DocReference.from_kind == "task", DocReference.relation == "deliverable",
                                      DocReference.from_id.in_(list(task_titles)))).all() if task_titles else []:
        deliverables.append({"doc_id": doc.id, "title": doc.title, "version": ref.pinned_version or doc.current_version,
                             "task_id": ref.from_id, "task": task_titles.get(ref.from_id)})

    rows = db.execute(select(AuditLog.action, func.count(AuditLog.id)).where(AuditLog.project_id == project.id)
                      .group_by(AuditLog.action)).all()
    events = db.execute(select(AuditLog).where(AuditLog.project_id == project.id, AuditLog.action.in_(NOTABLE))
                        .order_by(AuditLog.created_at).limit(20)).scalars().all()

    memo = next((d for d in db.execute(select(Doc).where(Doc.project_id == project.id, Doc.status == "active")
                                       .order_by(Doc.created_at)).scalars() if RETRO_TAG in (d.tags or [])), None)
    memo_out = None
    if memo is not None:
        from app.oadev.docs import _version
        v = _version(db, memo)
        memo_out = {"doc_id": memo.id, "version": memo.current_version, "body": v.body if v else "",
                    "updated_at": _iso(memo.updated_at), "updated_by": memo.updated_by}

    return success_response({
        "project": {"id": project.id, "name": project.name, "status": project.status},
        "period": {"from": _iso(start), "to": _iso(end), "closed": closed is not None, "days": days,
                   "closed_by": closed.actor_label if closed else None, "note": closed.reason if closed else None},
        "tasks": {"total": len(tasks), "by_status": by_status},
        "phases": phases,
        "cycle": {"median": m["cycle"]["median"], "p85": m["cycle"]["p85"], "points": len(m["cycle"]["points"])},
        "cost": {"input_tokens": sum(d["input_tokens"] for d in m["cost"]),
                 "output_tokens": sum(d["output_tokens"] for d in m["cost"]),
                 "reported_usd": m["cost_reported_usd"]},
        "deliverables": deliverables,
        "audit": {"by_action": {a: n for a, n in rows}, "total": sum(n for _, n in rows),
                  "events": [{"action": e.action, "at": _iso(e.created_at), "actor": e.actor_label,
                              "target_kind": e.target_kind, "target_id": e.target_id} for e in events]},
        "memo": memo_out, "memo_tag": RETRO_TAG,
    })


def _member_names(db: Session, mem: ProjectMember):
    """(email, display_name, agent row) for assignee_fields."""
    if mem.member_kind == "agent":   # assignee_fields takes the WorkspaceMember row (agent_type / model), not the name
        from app.models import WorkspaceMember
        p = db.get(Project, mem.project_id)
        wm = db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == p.workspace_id,
                                                      WorkspaceMember.agent_name == mem.agent_name)).scalars().first() if p else None
        return None, None, wm
    from app.models import User
    u = db.get(User, mem.user_id) if mem.user_id else None
    return (u.email if u else None), (u.display_name if u else None), None
