"""Project tasks (OAdev fork, prototype 4).

Registered on the projects router (imported at the bottom of
projects_router.py), so main.py needs no new line.

    GET    /v1/projects/{id}/tasks?network=&status=&phase=&assignee=&stalled=&sort=&limit=&offset=
    POST   /v1/projects/{id}/tasks {network, title, member_id, phase?, note?, channel?}
    PATCH  /v1/projects/{id}/tasks/{tid} {network, title?, note?, phase?, channel?, member_id?}
    POST   /v1/projects/{id}/tasks/{tid}/{action} {network, reason?}
    DELETE /v1/projects/{id}/tasks/{tid}?network=
    GET    /v1/oadev/tasks?network=&assignee=me&status=&stalled=&limit=&offset=   (across the workspace)

Same state machine, assignee check and owner actions as assignments
(app.oadev.workitems). Task specifics:

- Every task carries `work_state` and `closed_at` (Kie 2026-12-01, app.oadev.workstate). `status` is the
  assignee's own progress; `work_state` says whether the work is finished: a `done` task can be
  `awaiting_approval` (its workflow step's gate), `awaiting_verification` (its decomposition item) or
  `returned` (its next attempt is another task). Read `work_state` to know whether work is finished.

- Creating (decision D4): a signed-in person with workspace role member or
  above, or a proxy agent (bit), may create a task for anyone; any other
  agent only for itself; token-only callers (machine) may not create.
- A task created by its own assignee starts as `accepted` and sends no
  notice (nobody needs to accept their own work).
- `member_id` is SET NULL when the member leaves; `assignee_label` keeps who
  it was. Unassigned tasks are not reminded.
- Notices go to the task's `channel` when set, else the brief channel.
- Editing title / note / phase / channel: manage, or the assignee.
  Reassigning and deleting: manage.
"""

import logging
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import Channel, User, WorkspaceMember
from app.oadev import audit, docrefs
from app.oadev import workitems as wi
from app.oadev.delivery import deliver
from app.oadev.models import PHASES, Project, ProjectMember, ProjectTask, _now
from app.oadev.projects_router import (
    _can_edit, _channel_by_name, _is_uuid, _load_project, _load_view, _touch, _visible_channel, router,
)
from app.oadev.stall import is_stalled
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _Ctx

logger = logging.getLogger(__name__)

_MAX_TITLE = 200
STATUSES = ("requested", "accepted", "declined", "in_progress", "done")
DEFAULT_LIMIT, MAX_LIMIT = 100, 500


class TaskCreate(BaseModel):
    network: str
    title: str
    member_id: str
    phase: Optional[str] = None
    note: Optional[str] = None
    channel: Optional[str] = None  # channel name
    # prototype 13 §3: a channel of the task's own, and an idempotency key for retries
    create_channel: bool = False
    category_id: Optional[str] = None
    client_request_id: Optional[str] = None
    # U3: the GitHub issue this task stands for ({repo, number}); one task per issue and project
    issue: Optional[dict] = None
    # U5: the plan for the Gantt chart (ISO dates); due_date not before planned_start
    planned_start: Optional[str] = None
    due_date: Optional[str] = None


class TaskPatch(BaseModel):
    network: str
    title: Optional[str] = None
    note: Optional[str] = None
    phase: Optional[str] = None
    channel: Optional[str] = None  # "" clears
    member_id: Optional[str] = None
    issue: Optional[dict] = None   # U3: {repo, number} links the task to an issue; null unlinks
    planned_start: Optional[str] = None   # U5: ISO date; "" or null clears
    due_date: Optional[str] = None


class TaskAction(BaseModel):
    network: str
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean_title(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v[:_MAX_TITLE] if v else None


def _get_task(db: Session, project: Project, task_id: str) -> Optional[ProjectTask]:
    if not _is_uuid(task_id):
        return None
    return db.execute(
        select(ProjectTask).where(ProjectTask.id == task_id, ProjectTask.project_id == project.id)
    ).scalar_one_or_none()


def _label_for(db: Session, member: ProjectMember) -> str:
    if member.member_kind == "agent":
        return member.agent_name
    return db.execute(select(User.email).where(User.id == member.user_id)).scalar_one_or_none() or ""


def _may_create_for(db: Session, ctx: _Ctx, member: ProjectMember) -> Optional[str]:
    """None if allowed, else the refusal message (decision D4)."""
    v = ctx.viewer
    if v.is_agent:
        if v.agent_name in wi.proxy_agents() or wi.caller_is(db, ctx, member):
            return None
        return "Agents can only create tasks for themselves"
    if wi.is_person(ctx):
        return None if role_at_least(ctx.role, "member") else "Only workspace members can create tasks"
    return "Creating a task needs a signed-in person or an agent identity (X-Agent-Name)"


def _resolve_channel(db: Session, ctx: _Ctx, name: Optional[str]):
    """→ (channel_id | None, error_response | None)."""
    if not name:
        return None, None
    ch = _channel_by_name(db, ctx, name)
    if not _visible_channel(db, ctx, ch):
        return None, json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
    return ch.id, None


def _status_filter(raw: Optional[str]):
    if not raw:
        return [], None
    values = [s.strip() for s in raw.split(",") if s.strip()]
    bad = [s for s in values if s not in STATUSES]
    if bad:
        return None, json_response(ResponseCode.BAD_REQUEST, f"status must be among {', '.join(STATUSES)}")
    return values, None


def _member_ids_for_me(db: Session, ctx: _Ctx, project_ids=None) -> Optional[list]:
    """Project-member rows that are the caller; None if the caller is nobody in particular."""
    v = ctx.viewer
    q = select(ProjectMember.id)
    if v.is_agent:
        q = q.where(ProjectMember.member_kind == "agent", ProjectMember.agent_name == v.agent_name)
    elif wi.is_person(ctx):
        uid = db.execute(select(User.id).where(User.email == v.email)).scalar_one_or_none()
        if uid is None:
            return []
        q = q.where(ProjectMember.member_kind == "human", ProjectMember.user_id == uid)
    else:
        return None
    if project_ids is not None:
        q = q.where(ProjectMember.project_id.in_(project_ids))
    return list(db.execute(q).scalars().all())


def _query(db: Session, ctx: _Ctx, projects: list, status: Optional[str], phase: Optional[str],
           assignee: Optional[str], stalled: Optional[bool], sort: str, limit: int, offset: int,
           subtasks: str = "exclude"):
    """Filtered, sorted, paged rows → (rows, total, error).
    subtasks (prototype 9, §10): "exclude" (default: parent-level list), "only"."""
    statuses, err = _status_filter(status)
    if err:
        return None, 0, err
    if phase and phase not in PHASES:
        return None, 0, json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
    if sort not in ("created", "stalled"):
        return None, 0, json_response(ResponseCode.BAD_REQUEST, "sort must be created or stalled")
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    offset = max(0, int(offset or 0))
    ids = [p.id for p in projects]
    q = (select(ProjectTask, ProjectMember, User.email, User.display_name)
         .outerjoin(ProjectMember, ProjectMember.id == ProjectTask.member_id)
         .outerjoin(User, User.id == ProjectMember.user_id)
         .where(ProjectTask.project_id.in_(ids)))
    from app.oadev.decomposition import subtask_ids_query
    q = q.where(ProjectTask.id.in_(subtask_ids_query()) if subtasks == "only"
                else ProjectTask.id.notin_(subtask_ids_query()))
    if statuses:
        q = q.where(ProjectTask.status.in_(statuses))
    if phase:
        q = q.where(ProjectTask.phase == phase)
    if assignee:
        if assignee == "me":
            mine = _member_ids_for_me(db, ctx, ids)
            if mine is None:
                return None, 0, json_response(ResponseCode.BAD_REQUEST,
                                              "assignee=me needs a signed-in person or X-Agent-Name")
            q = q.where(ProjectTask.member_id.in_(mine or ["00000000-0000-0000-0000-000000000000"]))
        elif _is_uuid(assignee):
            q = q.where(ProjectTask.member_id == assignee)
        else:
            return None, 0, json_response(ResponseCode.BAD_REQUEST, "assignee must be a member id or me")
    q = q.order_by(ProjectTask.last_transition_at.asc() if sort == "stalled" else ProjectTask.created_at.asc(),
                   ProjectTask.id)
    rows = db.execute(q).all()
    if stalled is not None:
        now = _now()
        rows = [r for r in rows if (r[0].member_id is not None and is_stalled(r[0], now)) == stalled]
    total = len(rows)
    return rows[offset:offset + limit], total, None


def _serialize(db: Session, ctx: _Ctx, rows, projects_by_id: dict) -> list:
    if not rows:
        return []
    ws_id = next(iter(projects_by_id.values())).workspace_id
    agents = {w.agent_name: w for w in db.execute(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws_id)).scalars().all()}
    channel_ids = {r[0].channel_id for r in rows if r[0].channel_id}
    channels = {c.id: c for c in db.execute(select(Channel).where(Channel.id.in_(channel_ids))).scalars().all()} \
        if channel_ids else {}
    rights = {}
    now = _now()
    out = []
    # N3 (§6.2): a task whose work was returned (its next attempt is another task) carries 差し戻し済み in lists
    from app.oadev.models import OadevTaskVerification as _Ver
    ids = [r[0].id for r in rows]
    returned = set(db.execute(select(_Ver.task_id).where(_Ver.task_id.in_(ids), _Ver.result == "returned")).scalars())
    # Kie 2026-12-01 (design case B): the task's state as it really is — one place decides it (workstate.py)
    from app.oadev import workstate
    ws_of = workstate.states(db, [r[0] for r in rows])
    for t, m, email, display_name in rows:
        project = projects_by_id[t.project_id]
        if project.id not in rights:
            rights[project.id] = (_can_edit(db, ctx, project), wi.can_manage(db, ctx, project))
        can_edit, manage = rights[project.id]
        agent = agents.get(m.agent_name) if m is not None and m.member_kind == "agent" else None
        ch = channels.get(t.channel_id)
        acts = wi.actions(db, ctx, t, m, can_edit, manage)
        if "edit_note" not in acts and wi.caller_is(db, ctx, m):
            acts.append("edit_note")  # the assignee may edit its own task's text
        out.append({
            "id": t.id,
            "project_id": project.id,
            "project_name": project.name,
            "title": t.title,
            "phase": t.phase,
            "channel": ch.name if _visible_channel(db, ctx, ch) else None,
            # U9 A-3: the display name travels with the name, so the UI never shows channel-xxxx
            "channel_title": (ch.title or None) if _visible_channel(db, ctx, ch) else None,
            "assignee": wi.assignee_fields(m, email, display_name, agent, fallback_label=t.assignee_label),
            "created_by": t.created_by,
            "created_at": wi.iso(t.created_at),
            "issue_ref": {"repo": t.issue_repo, "number": t.issue_number, "url": t.issue_url}
            if t.issue_repo else None,
            "planned_start": t.planned_start.isoformat() if t.planned_start else None,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            **wi.state_fields(t, now),
            "returned": t.id in returned or ws_of[t.id]["work_state"] == "returned",
            # the stored status is the assignee's own progress; work_state says whether the work is finished
            "work_state": ws_of[t.id]["work_state"],
            "closed_at": wi.iso(ws_of[t.id]["closed_at"]),
            "actions": acts,
        })
    return out


def _page(db: Session, ctx: _Ctx, projects: list, *, mine_subtasks: bool = False, **filters):
    """Parent-level list (§10): sub-tasks are not peers of their parent; each parent
    carries a summary of its plan, and the sub-tasks are read through the parent's
    decomposition. For "my tasks", the caller's own sub-tasks come grouped under
    their parent in a separate section."""
    rows, total, err = _query(db, ctx, projects, **filters)
    if err:
        return err
    by_id = {p.id: p for p in projects}
    data = _serialize(db, ctx, rows, by_id)
    from app.oadev import decomposition as dec
    sums = dec.summaries(db, [t["id"] for t in data])
    for t in data:
        t["sub_tasks"] = sums.get(t["id"])
    body = {"tasks": data, "total": total, "phases": list(PHASES), "statuses": list(STATUSES)}
    if mine_subtasks:
        f = dict(filters, offset=0, limit=MAX_LIMIT)
        srows, _, _ = _query(db, ctx, projects, subtasks="only", **f)
        groups = {}
        for t in _serialize(db, ctx, srows, by_id):
            parent = dec.parent_of(db, t["id"])
            if parent is None:
                continue
            g = groups.setdefault(parent.id, {"parent": {"id": parent.id, "title": parent.title,
                                                         "project_id": parent.project_id, "status": parent.status,
                                                         "assignee": parent.assignee_label},
                                              "sub_tasks": []})
            g["sub_tasks"].append(t)
        body["my_sub_tasks"] = list(groups.values())
    return success_response(body)


def _notify(db: Session, ctx: _Ctx, project: Project, t: ProjectTask, member: ProjectMember, why: str):
    if wi.caller_is(db, ctx, member):
        return  # nobody needs to be told about their own task
    deliver(db, ctx.workspace, project, [member],
            wi.compose(project, t, member, f"担当を{why}しました。"),
            title=f"{project.name}: タスク「{t.title}」の{why}",
            meta={"kind": "task", "task_id": t.id, "project_id": project.id},
            channel_id=t.channel_id)


def _one(db: Session, ctx: _Ctx, project: Project, t: ProjectTask, extra: Optional[dict] = None):
    db.refresh(t)
    rows = db.execute(
        select(ProjectTask, ProjectMember, User.email, User.display_name)
        .outerjoin(ProjectMember, ProjectMember.id == ProjectTask.member_id)
        .outerjoin(User, User.id == ProjectMember.user_id)
        .where(ProjectTask.id == t.id)
    ).all()
    return success_response({"task": _serialize(db, ctx, rows, {project.id: project})[0], **(extra or {})})


def completion_line(db: Session, project: Project, t: ProjectTask) -> str:
    """U9 B-10: one line on where things stand after a completion report (parent, workflow, or the task alone)."""
    from app.oadev import decomposition as dec
    item = dec.item_of_task(db, t.id)
    if item is not None:
        d = db.get(dec.Decomp, item.decomposition_id)
        parent = db.get(ProjectTask, d.parent_task_id) if d else None
        if parent is not None:
            return f"タスクは完了報告済み。親「{parent.title}」の担当による検証待ちです。"
    from app.oadev.models import OadevWorkflowStep as WfStep, OadevWorkflowRun as WfRun
    step = db.execute(select(WfStep).where(WfStep.task_id == t.id).order_by(WfStep.started_at.desc())).scalars().first()
    if step is not None:   # read only: the run itself moves on its next read (the lazy sync), not here
        run = db.get(WfRun, step.run_id)
        specs = (run.snapshot or {}).get("steps", []) if run is not None else []
        keys = [s.get("key") for s in specs]
        spec = next((s for s in specs if s.get("key") == step.step_key), {})
        name = (run.snapshot or {}).get("name", "") if run is not None else ""
        if spec.get("requires_approval"):
            return f"タスクは完了。ワークフロー「{name}」のステップ「{spec.get('title') or step.step_key}」は承認待ちになります（人が承認します）。"
        if step.step_key in keys and keys.index(step.step_key) == len(keys) - 1:
            return f"タスクは完了。ワークフロー「{name}」も完了します。"
        return f"タスクは完了。ワークフロー「{name}」は次のステップへ進みます。"
    if dec.live_plan(db, t.id) is not None:
        return "親タスクは完了しました。"
    return "タスクは完了しました。"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/tasks")
def list_tasks(
    project_id: str,
    network: str = Query(...),
    status: Optional[str] = Query(None),
    phase: Optional[str] = Query(None),
    assignee: Optional[str] = Query(None),
    stalled: Optional[bool] = Query(None),
    sort: str = Query("created"),
    limit: int = Query(DEFAULT_LIMIT),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return _page(db, ctx, [project], status=status, phase=phase, assignee=assignee, stalled=stalled,
                 sort=sort, limit=limit, offset=offset)


@router.get("/oadev/tasks")
def list_my_tasks(
    network: str = Query(...),
    assignee: str = Query("me"),
    status: Optional[str] = Query(None),
    stalled: Optional[bool] = Query(None),
    sort: str = Query("created"),
    limit: int = Query(DEFAULT_LIMIT),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Tasks across every active project of the workspace (the workflow entry point)."""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if assignee != "me":
        return json_response(ResponseCode.BAD_REQUEST, "Only assignee=me is supported across projects")
    projects = db.execute(select(Project).where(Project.workspace_id == ctx.workspace.id,
                                                Project.status == "active")).scalars().all()
    if not projects:
        return success_response({"tasks": [], "total": 0, "phases": list(PHASES), "statuses": list(STATUSES)})
    return _page(db, ctx, list(projects), status=status, phase=None, assignee="me", stalled=stalled,
                 sort=sort, limit=limit, offset=offset, mine_subtasks=True)


@router.post("/projects/{project_id}/tasks")
def create_task(
    project_id: str,
    body: TaskCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if project.status == "archived":   # U9 A-1: a closed project takes no new work
        return json_response(ResponseCode.CONFLICT, "The project is closed; reopen it to ask for new work")
    # prototype 13 §3: the same key returns the same task; a different body under that key is 409
    crid = (body.client_request_id or "").strip()[:120] or None
    req_hash = None
    if crid:
        import hashlib
        import json as _json
        req_hash = hashlib.sha256(_json.dumps(body.model_dump(exclude={"network", "client_request_id"}),
                                              sort_keys=True, default=str).encode()).hexdigest()
        replay = _replay(db, ctx, project, crid, req_hash)
        if replay is not None:
            return replay
    if body.create_channel and body.channel:
        return json_response(ResponseCode.BAD_REQUEST, "Use either channel (link an existing one) or create_channel")
    title = _clean_title(body.title)
    if not title:
        return json_response(ResponseCode.BAD_REQUEST, f"title is required (max {_MAX_TITLE} chars)")
    if body.phase and body.phase not in PHASES:
        return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
    member = wi.member_in_project(db, project, body.member_id)
    if member is None:
        return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
    refusal = _may_create_for(db, ctx, member)
    if refusal:
        return json_response(ResponseCode.FORBIDDEN, refusal)
    channel_id, err = _resolve_channel(db, ctx, body.channel)
    if err:
        return err
    issue = None
    if body.issue is not None:
        from app.oadev import issues as iss
        issue, err = iss.validate(project, body.issue)
        if err:
            return err
        prior = iss.existing(db, project, issue[0], issue[1])
        if prior is not None:   # starting the same issue again: the task that already stands for it
            return _as_replay(db, ctx, project, prior)
    plan, err = _plan_dates(body.planned_start, body.due_date)
    if err:
        return err
    category = None
    if body.category_id:
        from app.oadev.categories import _cat
        category = _cat(db, project, body.category_id)
        if category is None:
            return json_response(ResponseCode.BAD_REQUEST, "category_id must be a category of this project")
    now = _now()
    own = wi.caller_is(db, ctx, member)
    t = ProjectTask(
        project_id=project.id, title=title, phase=body.phase or None, note=wi.clean_note(body.note),
        member_id=member.id, assignee_label=_label_for(db, member), channel_id=channel_id,
        created_by=ctx.viewer.label, requested_by=ctx.viewer.label,
        # self-assigned work is already accepted (decision 3)
        status="accepted" if own else "requested",
        responded_at=now if own else None, responded_by=ctx.viewer.label if own else None,
    )
    if issue is not None:
        t.issue_repo, t.issue_number, t.issue_url = issue
    t.planned_start, t.due_date = plan
    db.add(t)
    if issue is not None:
        from sqlalchemy.exc import IntegrityError
        try:
            db.flush()
        except IntegrityError:   # the same issue was started meanwhile: answer with that task
            db.rollback()
            from app.oadev import issues as iss
            prior = iss.existing(db, project, issue[0], issue[1])
            if prior is None:
                raise
            return _as_replay(db, ctx, project, prior)
    db.flush()
    audit.record(db, ctx, "task.create", "task", t.id, project_id=project.id,
                 diff=audit.created({"title": t.title, "phase": t.phase, "member_id": member.id,
                                     "assignee": t.assignee_label, "status": t.status, "note": t.note,
                                     "channel_id": t.channel_id,
                                     "issue": f"{t.issue_repo}#{t.issue_number}" if t.issue_repo else None}))
    if body.create_channel:
        from app.oadev.taskchannels import create_for
        create_for(db, ctx, project, t, member, category)
    if crid:
        from sqlalchemy.exc import IntegrityError
        from app.oadev.models import OadevTaskRequest
        db.add(OadevTaskRequest(project_id=project.id, client_request_id=crid, request_hash=req_hash, task_id=t.id))
        try:
            db.flush()
        except IntegrityError:   # the same key arrived meanwhile: answer as a replay
            db.rollback()
            return _replay(db, ctx, project, crid, req_hash)
    _touch(project)
    db.commit()
    if not own:
        _notify(db, ctx, project, t, member, "依頼")
    return _one(db, ctx, project, t)


def _parse_date(value):
    from datetime import date
    if value in (None, ""):
        return None, None
    try:
        return date.fromisoformat(str(value)[:10]), None
    except ValueError:
        return None, json_response(ResponseCode.BAD_REQUEST, "dates must be ISO (YYYY-MM-DD)")


def _plan_dates(start, due):
    """(planned_start, due_date) or an error: both optional, due not before start."""
    s, err = _parse_date(start)
    if err:
        return None, err
    d, err = _parse_date(due)
    if err:
        return None, err
    if s and d and d < s:
        return None, json_response(ResponseCode.BAD_REQUEST, "due_date is before planned_start")
    return (s, d), None


def _as_replay(db: Session, ctx: _Ctx, project: Project, t: ProjectTask):
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    return JSONResponse(content=jsonable_encoder(_one(db, ctx, project, t)), headers={"X-Idempotent-Replay": "true"})


def _replay(db: Session, ctx: _Ctx, project: Project, crid: str, req_hash: str):
    """An earlier request with this key: the same task (200, replayed), or 409 if the body differs."""
    from app.oadev.models import OadevTaskRequest
    prev = db.get(OadevTaskRequest, {"project_id": project.id, "client_request_id": crid})
    if prev is None:
        return None
    if prev.request_hash != req_hash:
        return json_response(ResponseCode.CONFLICT, "client_request_id was already used for a different request")
    t = db.get(ProjectTask, prev.task_id)
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    return JSONResponse(content=jsonable_encoder(_one(db, ctx, project, t)), headers={"X-Idempotent-Replay": "true"})


@router.patch("/projects/{project_id}/tasks/{task_id}")
def update_task(
    project_id: str,
    task_id: str,
    body: TaskPatch,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    t = _get_task(db, project, task_id)
    if t is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    current = db.get(ProjectMember, t.member_id) if t.member_id else None
    manage = wi.can_manage(db, ctx, project)
    fields = body.model_fields_set
    text_fields = fields & {"title", "note", "phase", "channel", "planned_start", "due_date"}
    if text_fields and not (manage or wi.caller_is(db, ctx, current)):
        return json_response(ResponseCode.FORBIDDEN, "Only the assignee, a project owner or an admin can edit this task")
    if fields & {"title", "note", "phase"}:
        from app.oadev.decomposition import frozen  # prototype 9: the parent is the goal, kept as it is
        if frozen(db, t.id):
            return json_response(ResponseCode.CONFLICT, "This task is decomposed; its title, note and phase stay as they are")
    values = {}
    if "title" in fields:
        title = _clean_title(body.title)
        if not title:
            return json_response(ResponseCode.BAD_REQUEST, f"title is required (max {_MAX_TITLE} chars)")
        values["title"] = title
    if "note" in fields:
        values["note"] = wi.clean_note(body.note)
    if "phase" in fields:
        if body.phase and body.phase not in PHASES:
            return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
        values["phase"] = body.phase or None
    if "channel" in fields:
        channel_id, err = _resolve_channel(db, ctx, body.channel)
        if err:
            return err
        values["channel_id"] = channel_id
    if fields & {"planned_start", "due_date"}:
        start = body.planned_start if "planned_start" in fields else (t.planned_start.isoformat() if t.planned_start else None)
        due = body.due_date if "due_date" in fields else (t.due_date.isoformat() if t.due_date else None)
        plan, err = _plan_dates(start, due)
        if err:
            return err
        values.update(planned_start=plan[0], due_date=plan[1])
    if "issue" in fields:
        if not manage:
            return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
        if body.issue is None:
            values.update(issue_repo=None, issue_number=None, issue_url=None)
        else:
            from app.oadev import issues as iss
            issue, err = iss.validate(project, body.issue)
            if err:
                return err
            other = iss.existing(db, project, issue[0], issue[1])
            if other is not None and other.id != t.id:
                return json_response(ResponseCode.CONFLICT, "Another task already stands for this issue")
            values.update(issue_repo=issue[0], issue_number=issue[1], issue_url=issue[2])
    reassigned_to = None
    if "member_id" in fields and body.member_id != t.member_id:
        if not manage:
            return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
        member = wi.member_in_project(db, project, body.member_id)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
        moved = wi.reassign_values(ctx, member.id)
        moved["assignee_label"] = _label_for(db, member)
        if not wi.transition(db, t, wi.REASSIGN_SOURCES, "requested", moved):
            db.rollback()
            return json_response(ResponseCode.CONFLICT, "A finished task cannot be reassigned; reopen it first")
        audit.record(db, ctx, "task.reassign", "task", t.id, project_id=project.id,
                     diff={"member_id": [t.member_id, member.id], "assignee": [t.assignee_label, moved["assignee_label"]],
                           "status": [t.status, "requested"]})
        reassigned_to = member
    if values:
        plain = lambda v: v.isoformat() if hasattr(v, "isoformat") else v  # noqa: E731 — dates as ISO in the audit diff
        diff = audit.changes({k: plain(getattr(t, k)) for k in values}, {k: plain(v) for k, v in values.items()})
        if diff:
            audit.record(db, ctx, "task.update", "task", t.id, project_id=project.id, diff=diff)
        values["updated_at"] = _now()
        db.execute(update(ProjectTask).where(ProjectTask.id == t.id).values(**values)
                   .execution_options(synchronize_session=False))
        if "title" in values:
            from app.oadev.taskchannels import follow_title  # prototype 13 §3
            follow_title(db, t.id, values["title"])
    _touch(project)
    db.commit()
    db.refresh(t)
    if reassigned_to is not None:
        _notify(db, ctx, project, t, reassigned_to, "差し替えて依頼")
    return _one(db, ctx, project, t)


@router.post("/projects/{project_id}/tasks/{task_id}/{action}")
def act_on_task(
    project_id: str,
    task_id: str,
    action: str,
    body: TaskAction,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if action not in wi.ASSIGNEE_ACTIONS and action not in wi.OWNER_ACTIONS and action != "take":
        return json_response(ResponseCode.NOT_FOUND, "Unknown action")
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    t = _get_task(db, project, task_id)
    if t is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    member = db.get(ProjectMember, t.member_id) if t.member_id else None
    if action == "take":   # U23
        return _take(db, ctx, project, t, member)
    err = wi.act(db, ctx, project, t, member, action, body.reason)
    if err:
        return err
    _touch(project)
    db.commit()
    db.refresh(t)
    if action == "rerequest" and member is not None:
        _notify(db, ctx, project, t, member, "再依頼")
    if action == "complete":
        if t.status == "done":
            from app.oadev import infonotes
            infonotes.task_done(db, ctx, project, t)   # N2: the person who asked hears it is done
            db.commit()
            from app.oadev import delivery     # N3 (N-b): #通知 carries completion only when the project asks
            delivery.post_notice(db, ctx.workspace, project, "done",
                                 f"【完了】「{t.title}」が終わりました（担当: {t.assignee_label or '—'}）",
                                 {"kind": "task_done", "task_id": t.id, "project_id": project.id})
        report = wi.clean_note(body.reason)
        if report and wi.is_person(ctx):
            _post_report(db, ctx, project, t, report)   # U23: a person's report goes to the task's channel too
        return _one(db, ctx, project, t, {"state": completion_line(db, project, t)})
    return _one(db, ctx, project, t)


def _take(db: Session, ctx, project: Project, t: ProjectTask, member: Optional[ProjectMember]):
    """U23 case A: an owner / admin takes the task over — reassigned to their own membership and accepted."""
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    if wi.caller_is(db, ctx, member):
        return json_response(ResponseCode.CONFLICT, "This task is already yours")
    mine = wi.own_member(db, ctx, project)
    if mine is None:
        return json_response(ResponseCode.CONFLICT, "Join the project's team first, then take the task over")
    now = _now()
    values = wi.reassign_values(ctx, mine.id)
    values.update(assignee_label=_label_for(db, mine), responded_at=now, responded_by=ctx.viewer.label)
    if not wi.transition(db, t, wi.TAKE_SOURCES, "accepted", values):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"A task that is {t.status} cannot be taken over")
    audit.record(db, ctx, "task.take", "task", t.id, project_id=project.id,
                 diff={"member_id": [t.member_id, mine.id], "assignee": [t.assignee_label, values["assignee_label"]],
                       "status": [t.status, "accepted"]})
    _touch(project)
    db.commit()
    db.refresh(t)
    return _one(db, ctx, project, t)


def _post_report(db: Session, ctx, project: Project, t: ProjectTask, report: str) -> None:
    """The person's completion report, posted in the task's own channel as theirs. It wakes nobody: the next
    step (verification, the final check) is reached through the inbox as for any completion."""
    from app.oadev.delivery import NO_AGENT, resolve_channel
    from app.routers.network import _emit_event_blocking
    from openagents.core.onm_events import Event
    ch = resolve_channel(db, project, t.channel_id)
    if ch is None:
        return
    try:
        event = Event(type="workspace.message.posted", source=f"human:{ctx.viewer.email}", target=f"channel/{ch.name}",
                      payload={"content": f"完了報告: {report}", "message_type": "chat", "sender_email": ctx.viewer.email},
                      metadata={"target_agents": [NO_AGENT], "oadev": {"kind": "task.report", "task_id": t.id}})
        _emit_event_blocking(event, ctx.workspace, db, token=ctx.workspace.password_hash)
    except Exception:   # the completion stands; the post is a courtesy
        import logging
        logging.getLogger(__name__).exception("U23: the completion report could not be posted")


@router.delete("/projects/{project_id}/tasks/{task_id}")
def delete_task(
    project_id: str,
    task_id: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    t = _get_task(db, project, task_id)
    if t is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    from app.oadev.models import OadevTaskDecomposition  # prototype 9
    if db.execute(select(OadevTaskDecomposition.id).where(OadevTaskDecomposition.parent_task_id == t.id)).first():
        return json_response(ResponseCode.CONFLICT, "This task has been decomposed; close it instead of deleting")
    audit.record(db, ctx, "task.delete", "task", t.id, project_id=project.id,
                 diff=audit.removed({"title": t.title, "member_id": t.member_id, "assignee": t.assignee_label,
                                     "status": t.status}))
    docrefs.drop_references(db, ctx, "task", t.id, project.id)  # prototype 5
    from app.oadev.envs import auto_release_for_task  # prototype 10, Q3
    auto_release_for_task(db, t.id, "task deleted")
    db.delete(t)
    _touch(project)
    db.commit()
    return success_response({"deleted": task_id})
