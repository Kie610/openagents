"""Execution environments and their allocation (OAdev fork, prototype 10).

    POST   /v1/oadev/envs {network, name, kind, location?, ref?, runbook_doc?, capacity?, note?}   admin / bit
    GET    /v1/oadev/envs?network=&include_archived=
    GET    /v1/oadev/envs/{eid}?network=
    PATCH  /v1/oadev/envs/{eid} {network, ...}                                                   admin / bit
    DELETE /v1/oadev/envs/{eid}?network=                       archive (409 while in use)        admin / bit
    POST   /v1/oadev/envs/{eid}/allocate {network, project_id, task_id?, member_id?, expires_at?, note?}
    POST   /v1/oadev/env-allocations/{aid}/release {network, reason?}

Environments belong to the workspace, not to a project; a project (and
optionally one of its tasks) holds an allocation for one of its members.

Exclusivity (decision ③): the environment row carries in_use. An allocation
is `UPDATE ... SET in_use = in_use + 1 WHERE in_use < capacity` and the
allocation row is inserted only when that matched one row; a release moves
the allocation active → released conditionally and only then decrements.
Concurrent allocations therefore never exceed capacity; a full environment
is 409 at once (no queue). reminders/run reconciles in_use with the active
rows and audits any correction.

Rights (D5): allocating for oneself — the member itself (an agent only for
itself); for someone else — owner action (signed-in owner/admin, or bit).
Releasing — the holder or an owner action; an owner releasing someone
else's allocation is a forced release and needs a reason.

No secrets (decision ⑤): location and ref are rejected when they look like a
credential; how to use an environment belongs in a runbook doc (prototype 5)
that names where secrets live, never the secrets.

Q3: an allocation bound to a task is released automatically when the task
becomes done / declined or is deleted (actor system:envs). Expiry never
releases; it only reminds the holder, then the owners.
"""

import re
from datetime import timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Workspace
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.audit_routes import parse_time
from app.oadev.delivery import deliver
from app.oadev.docs import _find_doc, _shared_manager
from app.oadev.models import OadevEnvAllocation as Alloc, OadevExecutionEnv as Env, Project, ProjectMember, ProjectTask, _now
from app.oadev.projects_router import _get_project, _is_uuid, _load_view, router
from app.response import ResponseCode, json_response, success_response

KINDS = ("dev-stack", "trial-stack", "unity", "device", "host", "other")
_KIND = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SYSTEM = ("system", "envs", "system:envs")
MAX_CAPACITY = 100
_SECRETISH = [
    re.compile(r"(?i)\b(token|password|passwd|secret|api[_-]?key|access[_-]?key)\s*[=:]\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*(PRIVATE )?KEY-----"),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._\-]{16,}"),
    re.compile(r"\b(sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_\-]{16,}"),
    re.compile(r"[A-Za-z0-9+]{40,}={0,2}"),               # long base64 / hex run (paths have separators)
    re.compile(r"://[^/\s:@]+:[^/\s@]+@"),                  # user:password@host
]


def looks_secret(value: Optional[str]) -> bool:
    return bool(value) and any(p.search(value) for p in _SECRETISH)


class EnvBody(BaseModel):
    network: str
    name: Optional[str] = None
    kind: Optional[str] = None
    location: Optional[str] = None
    ref: Optional[str] = None
    runbook_doc: Optional[str] = None
    capacity: Optional[int] = None
    note: Optional[str] = None


class AllocBody(BaseModel):
    network: str
    project_id: str
    task_id: Optional[str] = None
    member_id: Optional[str] = None
    expires_at: Optional[str] = None
    note: Optional[str] = None


class ReleaseBody(BaseModel):
    network: str
    reason: Optional[str] = None


def _env_rec(db, ctx, env: Env, action: str, *, project_id=None, diff=None, reason=None, target=None):
    kind, tid = target or ("env", env.id)
    if ctx is not None:
        audit.record(db, ctx, action, kind, tid, project_id=project_id, diff=diff, reason=reason)
    else:
        audit.record(db, None, action, kind, tid, project_id=project_id, diff=diff, reason=reason,
                     workspace_id=env.workspace_id, actor=SYSTEM)


def _alloc_out(db, a: Alloc) -> dict:
    return {"id": a.id, "env_id": a.env_id, "project_id": a.project_id, "task_id": a.task_id,
            "holder": a.holder_label, "holder_member_id": a.holder_member_id, "status": a.status, "note": a.note,
            "allocated_by": a.allocated_by, "allocated_at": wi.iso(a.allocated_at), "expires_at": wi.iso(a.expires_at),
            "released_at": wi.iso(a.released_at), "released_by": a.released_by, "release_reason": a.release_reason}


def _env_out(db, e: Env, *, detail=False) -> dict:
    out = {"id": e.id, "name": e.name, "kind": e.kind, "location": e.location, "ref": e.ref,
           "runbook_doc_id": e.runbook_doc_id, "capacity": e.capacity, "in_use": e.in_use, "status": e.status,
           "note": e.note, "created_by": e.created_by, "updated_at": wi.iso(e.updated_at)}
    active = db.execute(select(Alloc).where(Alloc.env_id == e.id, Alloc.status == "active")
                        .order_by(Alloc.allocated_at)).scalars().all()
    out["allocations"] = [_alloc_out(db, a) for a in active]
    if detail:
        hist = db.execute(select(Alloc).where(Alloc.env_id == e.id, Alloc.status == "released")
                          .order_by(Alloc.released_at.desc()).limit(50)).scalars().all()
        out["history"] = [_alloc_out(db, a) for a in hist]
    return out


def _validate(db, ctx, body: EnvBody, fields: set):
    """→ (values, error)."""
    values = {}
    if "name" in fields:
        name = (body.name or "").strip()[:120]
        if not name:
            return None, "name is required"
        values["name"] = name
    if "kind" in fields:
        if not _KIND.match(body.kind or ""):
            return None, f"kind: lowercase letters, digits and '-' (suggested: {', '.join(KINDS)})"
        values["kind"] = body.kind
    for k in ("location", "ref"):
        if k in fields:
            v = (getattr(body, k) or "").strip()[:500] or None
            if looks_secret(v):
                return None, f"{k} looks like it holds a secret; name where the secret lives instead (and put how-to in a runbook doc)"
            values[k] = v
    if "note" in fields:
        n = wi.clean_note(body.note)
        if looks_secret(n):
            return None, "note looks like it holds a secret"
        values["note"] = n
    if "capacity" in fields and body.capacity is not None:
        if not (1 <= body.capacity <= MAX_CAPACITY):
            return None, f"capacity: 1 to {MAX_CAPACITY}"
        values["capacity"] = body.capacity
    if "runbook_doc" in fields:
        if body.runbook_doc:
            doc = _find_doc(db, ctx, body.runbook_doc)
            if doc is None:
                return None, "unknown runbook_doc"
            values["runbook_doc_id"] = doc.id
        else:
            values["runbook_doc_id"] = None
    return values, None


def _load_env(db, network, token, authorization, eid):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, err
    e = db.get(Env, eid) if _is_uuid(eid) else None
    if e is None or str(e.workspace_id) != ctx.wid:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Environment not found")
    return ctx, e, None


# ---------------------------------------------------------------------------
# Environments
# ---------------------------------------------------------------------------

@router.post("/oadev/envs")
def create_env(body: EnvBody, db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) registers environments")
    fields = body.model_fields_set | {"name", "kind"}
    values, problem = _validate(db, ctx, body, fields)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    e = Env(workspace_id=ctx.workspace.id, created_by=ctx.viewer.label, updated_by=ctx.viewer.label,
            capacity=values.pop("capacity", 1), **values)
    db.add(e)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "An environment with this name already exists")
    _env_rec(db, ctx, e, "env.create", diff=audit.created({"name": e.name, "kind": e.kind, "capacity": e.capacity,
                                                           "location": e.location, "ref": e.ref}))
    db.commit()
    return success_response({"env": _env_out(db, e), "kinds": list(KINDS)})


@router.get("/oadev/envs")
def list_envs(network: str = Query(...), include_archived: Optional[str] = Query(None), db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    q = select(Env).where(Env.workspace_id == ctx.workspace.id)
    if str(include_archived).lower() not in ("1", "true"):
        q = q.where(Env.status == "active")
    return success_response({"envs": [_env_out(db, e) for e in db.execute(q.order_by(Env.name)).scalars()],
                             "kinds": list(KINDS), "can_manage": _shared_manager(ctx)})


@router.get("/oadev/envs/{eid}")
def get_env(eid: str, network: str = Query(...), db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, e, err = _load_env(db, network, x_workspace_token, authorization, eid)
    return err or success_response({"env": _env_out(db, e, detail=True), "kinds": list(KINDS), "can_manage": _shared_manager(ctx)})


@router.patch("/oadev/envs/{eid}")
def update_env(eid: str, body: EnvBody, db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, e, err = _load_env(db, body.network, x_workspace_token, authorization, eid)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) changes environments")
    values, problem = _validate(db, ctx, body, body.model_fields_set - {"network"})
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    if "capacity" in values:  # never below what is in use (conditional, like the allocation itself)
        res = db.execute(update(Env).where(Env.id == e.id, Env.in_use <= values["capacity"])
                         .values(capacity=values["capacity"]).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            db.rollback()
            return json_response(ResponseCode.CONFLICT, f"{e.in_use} allocation(s) are active; release them first")
    diff = audit.changes({k: getattr(e, k) for k in values}, values)
    for k, v in values.items():
        if k != "capacity":
            setattr(e, k, v)
    e.updated_by, e.updated_at = ctx.viewer.label, _now()
    if diff:
        _env_rec(db, ctx, e, "env.update", diff=diff)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "An environment with this name already exists")
    db.refresh(e)
    return success_response({"env": _env_out(db, e)})


@router.delete("/oadev/envs/{eid}")
def archive_env(eid: str, network: str = Query(...), db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, e, err = _load_env(db, network, x_workspace_token, authorization, eid)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) archives environments")
    res = db.execute(update(Env).where(Env.id == e.id, Env.in_use == 0, Env.status == "active")
                     .values(status="archived", updated_by=ctx.viewer.label, updated_at=_now())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The environment is in use (or already archived)")
    _env_rec(db, ctx, e, "env.archive", diff={"status": ["active", "archived"]})
    db.commit()
    db.refresh(e)
    return success_response({"env": _env_out(db, e)})


# ---------------------------------------------------------------------------
# Allocation
# ---------------------------------------------------------------------------

@router.post("/oadev/envs/{eid}/allocate")
def allocate(eid: str, body: AllocBody, db: Session = Depends(get_db),
             x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, e, err = _load_env(db, body.network, x_workspace_token, authorization, eid)
    if err:
        return err
    project = _get_project(db, ctx, body.project_id)
    if project is None:
        return json_response(ResponseCode.NOT_FOUND, "Project not found")
    task = None
    if body.task_id:
        task = db.get(ProjectTask, body.task_id) if _is_uuid(body.task_id) else None
        if task is None or task.project_id != project.id:
            return json_response(ResponseCode.BAD_REQUEST, "task_id must be a task of this project")
        if task.status not in ("requested", "accepted", "in_progress"):
            return json_response(ResponseCode.CONFLICT, "The task is finished")
    if body.member_id:
        member = wi.member_in_project(db, project, body.member_id)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
    else:
        member = next((m for m in db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id))
                       .scalars() if wi.caller_is(db, ctx, m)), None)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, "You are not a member of this project; pass member_id")
    if not wi.caller_is(db, ctx, member) and not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, "Allocating for someone else is an owner action")
    try:
        expires = parse_time(body.expires_at) if body.expires_at else None
    except ValueError:
        return json_response(ResponseCode.BAD_REQUEST, "expires_at must be an ISO datetime")
    note = wi.clean_note(body.note)
    if looks_secret(note):
        return json_response(ResponseCode.BAD_REQUEST, "note looks like it holds a secret")
    res = db.execute(update(Env).where(Env.id == e.id, Env.status == "active", Env.in_use < Env.capacity)
                     .values(in_use=Env.in_use + 1).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        db.refresh(e)
        return json_response(ResponseCode.CONFLICT, f"{e.name} is in use ({e.in_use}/{e.capacity})",
                             data={"env": _env_out(db, e)})
    from app.oadev.tasks import _label_for
    a = Alloc(workspace_id=ctx.workspace.id, env_id=e.id, project_id=project.id, task_id=task.id if task else None,
              holder_member_id=member.id, holder_label=_label_for(db, member), note=note,
              allocated_by=ctx.viewer.label, expires_at=expires)
    db.add(a)
    db.flush()
    _env_rec(db, ctx, e, "env.allocate", project_id=project.id, target=("env_allocation", a.id),
             diff=audit.created({"env": e.name, "holder": a.holder_label, "task_id": a.task_id,
                                 "expires_at": wi.iso(expires)}))
    db.commit()
    db.refresh(e)
    return success_response({"allocation": _alloc_out(db, a), "env": _env_out(db, e)})


def _release(db, ctx, a: Alloc, *, by: str, reason: Optional[str], action: str) -> bool:
    """active → released (conditional), then in_use - 1. No commit."""
    res = db.execute(update(Alloc).where(Alloc.id == a.id, Alloc.status == "active")
                     .values(status="released", released_at=_now(), released_by=by, release_reason=reason)
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    db.execute(update(Env).where(Env.id == a.env_id, Env.in_use > 0).values(in_use=Env.in_use - 1)
               .execution_options(synchronize_session=False))
    e = db.get(Env, a.env_id)
    _env_rec(db, ctx, e, action, project_id=a.project_id, target=("env_allocation", a.id), reason=reason,
             diff={"status": ["active", "released"], "holder": [a.holder_label, a.holder_label]})
    return True


@router.post("/oadev/env-allocations/{aid}/release")
def release(aid: str, body: ReleaseBody, db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    a = db.get(Alloc, aid) if _is_uuid(aid) else None
    if a is None or str(a.workspace_id) != ctx.wid:
        return json_response(ResponseCode.NOT_FOUND, "Allocation not found")
    project = db.get(Project, a.project_id)
    holder = db.get(ProjectMember, a.holder_member_id) if a.holder_member_id else None
    own = wi.caller_is(db, ctx, holder)
    if not own and not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, "Only the holder or an owner releases this allocation")
    reason = wi.clean_note(body.reason)
    if not own and not reason:
        return json_response(ResponseCode.BAD_REQUEST, "Releasing someone else's allocation needs a reason")
    if not _release(db, ctx, a, by=ctx.viewer.label, reason=reason or "released by the holder",
                    action="env.release" if own else "env.force_release"):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Already released")
    db.commit()
    if not own and holder is not None:
        ws = db.get(Workspace, project.workspace_id)
        deliver(db, ws, project, [holder],
                f"環境「{db.get(Env, a.env_id).name}」の割当てが owner によって解放されました。理由: {reason}",
                title=f"{project.name}: 環境の割当ての解放", meta={"kind": "env_release", "allocation_id": a.id})
    db.refresh(a)
    return success_response({"allocation": _alloc_out(db, a)})


# ---------------------------------------------------------------------------
# Hooks: task end (Q3) and reminders/run (D4, reconcile)
# ---------------------------------------------------------------------------

def auto_release_for_task(db: Session, task_id: str, why: str) -> int:
    """Release every active allocation bound to the task (no commit)."""
    rows = db.execute(select(Alloc).where(Alloc.task_id == task_id, Alloc.status == "active")).scalars().all()
    n = 0
    for a in rows:
        n += _release(db, None, a, by="system:envs", reason=why, action="env.auto_release")
    return n


def sync_workspace(db: Session, workspace, now=None) -> list:
    from app.oadev.stall import interval, max_reminders, stall_hours
    report = []
    now = now or _now()
    # reconcile in_use with the active rows
    for e in db.execute(select(Env).where(Env.workspace_id == workspace.id)).scalars().all():
        n = db.execute(select(func.count(Alloc.id)).where(Alloc.env_id == e.id, Alloc.status == "active")).scalar_one()
        if n != e.in_use and n <= e.capacity:
            before = e.in_use
            e.in_use = n
            _env_rec(db, None, e, "env.reconcile", diff={"in_use": [before, n]})
            db.commit()
            report.append({"kind": "env", "env_id": e.id, "step": "reconciled", "in_use": n})
    # overdue / long-held allocations: remind the holder, then tell the owners once
    long_hold = timedelta(hours=stall_hours()["in_progress"])
    for a in db.execute(select(Alloc).where(Alloc.workspace_id == workspace.id, Alloc.status == "active")).scalars().all():
        start = a.expires_at or (a.allocated_at + long_hold if a.allocated_at else None)
        if start is not None and start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        last = a.last_reminded_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if start is None or now < start or (last is not None and now - last < interval()):
            continue
        count = a.remind_count or 0
        if count > max_reminders():
            continue
        res = db.execute(update(Alloc).where(Alloc.id == a.id, Alloc.remind_count == count)
                         .values(remind_count=count + 1, last_reminded_at=now).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            db.rollback()
            continue
        e = db.get(Env, a.env_id)
        project = db.get(Project, a.project_id)
        ws = db.get(Workspace, project.workspace_id)
        holder = db.get(ProjectMember, a.holder_member_id) if a.holder_member_id else None
        escalate = count >= max_reminders()
        _env_rec(db, None, e, "env.escalated" if escalate else "env.reminded", project_id=project.id,
                 target=("env_allocation", a.id), diff={"remind_count": [count, count + 1]})
        db.commit()
        if escalate:
            owners = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                            ProjectMember.role == "owner")).scalars().all()
            deliver(db, ws, project, owners,
                    f"環境「{e.name}」の割当て（{a.holder_label}）が、催促の上限を過ぎても解放されていません。"
                    f"必要なら理由を付けて強制解放してください（POST /v1/oadev/env-allocations/{a.id}/release）。",
                    title=f"{project.name}: 環境の解放漏れ", meta={"kind": "env_escalation", "allocation_id": a.id})
        elif holder is not None:
            deliver(db, ws, project, [holder],
                    f"環境「{e.name}」の割当てが" + ("期限を過ぎています" if a.expires_at else "長く続いています")
                    + f"。使い終わっていたら解放してください（POST /v1/oadev/env-allocations/{a.id}/release）。"
                    f"催促 {count + 1}/{max_reminders()} 回目。",
                    title=f"{project.name}: 環境の解放", meta={"kind": "env_reminder", "allocation_id": a.id})
        report.append({"kind": "env", "allocation_id": a.id, "step": "escalate" if escalate else "remind"})
    return report
