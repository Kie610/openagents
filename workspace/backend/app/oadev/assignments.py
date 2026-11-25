"""Project assignments (OAdev fork, prototypes 2-3; on the shared state machine since 4).

Registered on the projects router (imported at the bottom of
projects_router.py), so main.py needs no new line.

    GET    /v1/projects/{id}/assignments?network=                      view
    POST   /v1/projects/{id}/assignments {network, phase, member_id, note?}   edit
    PATCH  /v1/projects/{id}/assignments/{aid} {network, member_id?, note?}   note: edit, member_id: manage
    POST   /v1/projects/{id}/assignments/{aid}/{action} {network, reason?}
    DELETE /v1/projects/{id}/assignments/{aid}?network=                manage

edit   = project owner, workspace admin, or a workspace-token caller (prototype 1).
manage = owner actions (rerequest, reopen, reassign, delete), allow-listed:
         a signed-in admin / project owner, or a proxy agent (bit). Other
         agents and token-only callers are refused (prototype 3, Q3).

The transition table, the assignee check ("the caller *is* the assigned
member"; agents only with X-Agent-Name, no owner proxy) and the per-row
actions live in app.oadev.workitems, shared with tasks.

Creating, re-requesting and reassigning send one notice through
app.oadev.delivery (agents: targeted chat in the brief channel; people:
inbox notification). Stall reminders live in app.oadev.reminders.
"""

import logging
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, WorkspaceMember
from app.oadev import audit, docrefs
from app.oadev import workitems as wi
from app.oadev.delivery import deliver
from app.oadev.models import PHASES, Project, ProjectAssignment, ProjectMember, _now
from app.oadev.projects_router import _can_edit, _is_uuid, _load_project, _touch, router
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _Ctx

logger = logging.getLogger(__name__)

# Re-exported for older imports (reminders, tests).
ASSIGNEE_ACTIONS = wi.ASSIGNEE_ACTIONS
OWNER_ACTIONS = wi.OWNER_ACTIONS
_PHASE_LABEL_JA = wi.PHASE_LABEL_JA
IDENTIFY_HINT = wi.IDENTIFY_HINT
MANAGE_HINT = wi.MANAGE_HINT
proxy_agents = wi.proxy_agents
can_manage = wi.can_manage
compose = wi.compose


class AssignmentCreate(BaseModel):
    network: str
    phase: str
    member_id: str
    note: Optional[str] = None


class AssignmentPatch(BaseModel):
    network: str
    member_id: Optional[str] = None
    note: Optional[str] = None


class AssignmentAction(BaseModel):
    network: str
    reason: Optional[str] = None


def _get_assignment(db: Session, project: Project, assignment_id: str) -> Optional[ProjectAssignment]:
    if not _is_uuid(assignment_id):
        return None
    return db.execute(
        select(ProjectAssignment).where(
            ProjectAssignment.id == assignment_id, ProjectAssignment.project_id == project.id)
    ).scalar_one_or_none()


def _serialize_all(db: Session, ctx: _Ctx, project: Project) -> list:
    rows = db.execute(
        select(ProjectAssignment, ProjectMember, User.email, User.display_name)
        .join(ProjectMember, ProjectMember.id == ProjectAssignment.member_id)
        .outerjoin(User, User.id == ProjectMember.user_id)
        .where(ProjectAssignment.project_id == project.id)
    ).all()
    agents = {
        w.agent_name: w for w in db.execute(
            select(WorkspaceMember).where(WorkspaceMember.workspace_id == project.workspace_id)
        ).scalars().all()
    }
    can_edit = _can_edit(db, ctx, project)
    manage = wi.can_manage(db, ctx, project)
    now = _now()
    order = {p: i for i, p in enumerate(PHASES)}
    out = []
    for a, m, email, display_name in sorted(rows, key=lambda r: (order.get(r[0].phase, 99), r[0].phase)):
        agent = agents.get(m.agent_name) if m.member_kind == "agent" else None
        out.append({
            "id": a.id,
            "phase": a.phase,
            "assignee": wi.assignee_fields(m, email, display_name, agent),
            **wi.state_fields(a, now),
            "actions": wi.actions(db, ctx, a, m, can_edit, manage),
        })
    return out


def _response(db: Session, ctx: _Ctx, project: Project):
    return success_response({"phases": list(PHASES), "assignments": _serialize_all(db, ctx, project)})


def _notify(db: Session, ctx: _Ctx, project: Project, a: ProjectAssignment, member: ProjectMember, why: str):
    """The request notice (create / re-request / reassign), through the shared delivery path."""
    deliver(db, ctx.workspace, project, [member],
            wi.compose(project, a, member, f"担当を{why}しました。受諾か辞退で返事をしてください。"),
            title=f"{project.name}: 担当の{why}",
            meta={"kind": "assignment", "assignment_id": a.id, "project_id": project.id})


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/assignments")
def list_assignments(
    project_id: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return _response(db, ctx, project)


@router.post("/projects/{project_id}/assignments")
def create_assignment(
    project_id: str,
    body: AssignmentCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    if body.phase not in PHASES:
        return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
    member = wi.member_in_project(db, project, body.member_id)
    if member is None:
        return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
    if db.execute(select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == project.id, ProjectAssignment.phase == body.phase)).first():
        return json_response(ResponseCode.CONFLICT, "This phase already has an assignment")
    a = ProjectAssignment(project_id=project.id, phase=body.phase, member_id=member.id, status="requested",
                          note=wi.clean_note(body.note), requested_by=ctx.viewer.label)
    db.add(a)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "This phase already has an assignment")
    audit.record(db, ctx, "assignment.create", "assignment", a.id, project_id=project.id,
                 diff=audit.created({"phase": a.phase, "member_id": member.id,
                                     "assignee": wi.member_label(member, None) or member.user_id,
                                     "status": "requested", "note": a.note}))
    _touch(project)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "This phase already has an assignment")
    _notify(db, ctx, project, a, member, "依頼")
    return _response(db, ctx, project)


@router.patch("/projects/{project_id}/assignments/{assignment_id}")
def update_assignment(
    project_id: str,
    assignment_id: str,
    body: AssignmentPatch,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    a = _get_assignment(db, project, assignment_id)
    if a is None:
        return json_response(ResponseCode.NOT_FOUND, "Assignment not found")
    fields = body.model_fields_set
    reassigned_to = None
    if "member_id" in fields and body.member_id != a.member_id:
        if not wi.can_manage(db, ctx, project):
            return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
        member = wi.member_in_project(db, project, body.member_id)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
        # Reassign: back to requested, the previous assignee's record is cleared (decision 2).
        if not wi.transition(db, a, wi.REASSIGN_SOURCES, "requested", wi.reassign_values(ctx, member.id)):
            db.rollback()
            return json_response(ResponseCode.CONFLICT, "A finished assignment cannot be reassigned; reopen it first")
        audit.record(db, ctx, "assignment.reassign", "assignment", a.id, project_id=project.id,
                     diff={"member_id": [a.member_id, member.id], "status": [a.status, "requested"]})
        reassigned_to = member
    if "note" in fields and wi.clean_note(body.note) != a.note:
        audit.record(db, ctx, "assignment.update", "assignment", a.id, project_id=project.id,
                     diff=audit.changes({"note": a.note}, {"note": wi.clean_note(body.note)}))
    if "note" in fields:
        db.execute(update(ProjectAssignment).where(ProjectAssignment.id == a.id)
                   .values(note=wi.clean_note(body.note), updated_at=_now())
                   .execution_options(synchronize_session=False))
    _touch(project)
    db.commit()
    db.refresh(a)
    if reassigned_to is not None:
        _notify(db, ctx, project, a, reassigned_to, "差し替えて依頼")
    return _response(db, ctx, project)


@router.post("/projects/{project_id}/assignments/{assignment_id}/{action}")
def act_on_assignment(
    project_id: str,
    assignment_id: str,
    action: str,
    body: AssignmentAction,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if action not in wi.ASSIGNEE_ACTIONS and action not in wi.OWNER_ACTIONS:
        return json_response(ResponseCode.NOT_FOUND, "Unknown action")
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    a = _get_assignment(db, project, assignment_id)
    if a is None:
        return json_response(ResponseCode.NOT_FOUND, "Assignment not found")
    member = db.get(ProjectMember, a.member_id)
    err = wi.act(db, ctx, project, a, member, action, body.reason)
    if err:
        return err
    _touch(project)
    db.commit()
    db.refresh(a)
    if action == "rerequest":
        _notify(db, ctx, project, a, member, "再依頼")
    return _response(db, ctx, project)


@router.delete("/projects/{project_id}/assignments/{assignment_id}")
def delete_assignment(
    project_id: str,
    assignment_id: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    a = _get_assignment(db, project, assignment_id)
    if a is None:
        return json_response(ResponseCode.NOT_FOUND, "Assignment not found")
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    audit.record(db, ctx, "assignment.delete", "assignment", a.id, project_id=project.id,
                 diff=audit.removed({"phase": a.phase, "member_id": a.member_id, "status": a.status}))
    docrefs.drop_references(db, ctx, "assignment", a.id, project.id)  # prototype 5
    db.delete(a)  # decision Q4: physical delete in prototype 2
    _touch(project)
    db.commit()
    return _response(db, ctx, project)
