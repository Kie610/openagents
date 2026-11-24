"""Project assignments (OAdev fork, prototypes 2-3).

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

Transitions (anything else is 409; each is a conditional UPDATE on the
expected source status, so a double click is 409 too):

    accept     assignee      requested            -> accepted
    decline    assignee      requested|accepted   -> declined
    start      assignee      accepted             -> in_progress
    complete   assignee      in_progress          -> done
    rerequest  manage        declined             -> requested
    reopen     manage        done                 -> in_progress
    PATCH member_id (reassign) manage: any but done -> requested,
               clearing the previous assignee's transition record
Every transition also resets the reminder state (prototype 3).

"Assignee" means the caller *is* the assigned member: a signed-in person
whose account is the member, or an agent principal (workspace token plus
X-Agent-Name) whose name matches. A token without X-Agent-Name is not
anyone in particular, so assignee actions refuse it with a 403 that shows
the header. Owners/admins never act on an assignee's behalf.

Creating, re-requesting and reassigning send one notice through
app.oadev.delivery (agents: targeted chat in the brief channel; people:
inbox notification). Stall reminders live in app.oadev.reminders.
"""

import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import User, WorkspaceMember
from app.oadev.delivery import deliver
from app.oadev.stall import is_stalled
from app.oadev.models import PHASES, Project, ProjectAssignment, ProjectMember, _now
from app.oadev.projects_router import (
    _can_edit, _is_project_owner, _is_uuid, _load_project, _touch, router,
)
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _Ctx

logger = logging.getLogger(__name__)

_MAX_NOTE = 2000

ASSIGNEE_ACTIONS = {
    "accept": (("requested",), "accepted"),
    "decline": (("requested", "accepted"), "declined"),
    "start": (("accepted",), "in_progress"),
    "complete": (("in_progress",), "done"),
}
OWNER_ACTIONS = {
    "rerequest": (("declined",), "requested"),
    "reopen": (("done",), "in_progress"),
}

# Notification text is posted server-side; label the phase key for readers.
_PHASE_LABEL_JA = {"research": "調査", "hearing": "ヒアリング", "design": "設計", "implementation": "実装", "test": "テスト"}

IDENTIFY_HINT = (
    "Assignee actions need to know which agent is calling. "
    "Send the header 'X-Agent-Name: <your agent name>' together with X-Workspace-Token."
)


MANAGE_HINT = "Only a signed-in project owner or workspace admin (or the proxy agent) can do this"


def proxy_agents() -> set:
    """Agents allowed to do owner actions on people's behalf (decision Q3: bit)."""
    return {n.strip() for n in os.environ.get("OADEV_PROXY_AGENTS", "bit").split(",") if n.strip()}


def can_manage(db: Session, ctx: _Ctx, project: Project) -> bool:
    """Owner actions (re-request, reassign, delete, reopen): allow-list, not deny-list.

    A signed-in person who is a workspace admin/owner or a project owner, or
    an agent principal named in proxy_agents(). Every other agent and any
    token-only (machine) caller is refused — denying only agents would let a
    caller drop X-Agent-Name and pass as machine.
    """
    v = ctx.viewer
    if v.is_agent:
        return v.agent_name in proxy_agents()
    if v.kind != "human" or not v.email:
        return False
    return role_at_least(ctx.role, "admin") or _is_project_owner(db, ctx, project)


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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _clean_note(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v[:_MAX_NOTE] or None


def _member_in_project(db: Session, project: Project, member_id: Optional[str]) -> Optional[ProjectMember]:
    """The member, only if it belongs to *this* project (R1(b))."""
    if not _is_uuid(member_id):
        return None
    return db.execute(
        select(ProjectMember).where(ProjectMember.id == member_id, ProjectMember.project_id == project.id)
    ).scalar_one_or_none()


def _get_assignment(db: Session, project: Project, assignment_id: str) -> Optional[ProjectAssignment]:
    if not _is_uuid(assignment_id):
        return None
    return db.execute(
        select(ProjectAssignment).where(
            ProjectAssignment.id == assignment_id, ProjectAssignment.project_id == project.id)
    ).scalar_one_or_none()


def _caller_is(db: Session, ctx: _Ctx, member: ProjectMember) -> bool:
    """Is the caller this member? Agents only via an agent principal."""
    if member.member_kind == "agent":
        return ctx.viewer.is_agent and ctx.viewer.agent_name == member.agent_name
    if not ctx.viewer.email or ctx.viewer.is_agent or ctx.viewer.machine:
        return False
    uid = db.execute(select(User.id).where(User.email == ctx.viewer.email)).scalar_one_or_none()
    return uid is not None and uid == member.user_id


def _member_label(member: ProjectMember, email: Optional[str]) -> str:
    return member.agent_name if member.member_kind == "agent" else (email or "")


def _actions(db: Session, ctx: _Ctx, project: Project, a: ProjectAssignment,
             member: ProjectMember, can_edit: bool, manage: bool) -> list:
    out = []
    if _caller_is(db, ctx, member):
        out += [name for name, (src, _) in ASSIGNEE_ACTIONS.items() if a.status in src]
    if manage:
        out += [name for name, (src, _) in OWNER_ACTIONS.items() if a.status in src]
        if a.status != "done":
            out.append("reassign")
    if can_edit:
        out.append("edit_note")
    if manage:
        out.append("delete")
    return out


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
    manage = can_manage(db, ctx, project)
    now = _now()
    order = {p: i for i, p in enumerate(PHASES)}
    out = []
    for a, m, email, display_name in sorted(rows, key=lambda r: (order.get(r[0].phase, 99), r[0].phase)):
        agent = agents.get(m.agent_name) if m.member_kind == "agent" else None
        out.append({
            "id": a.id,
            "phase": a.phase,
            "status": a.status,
            "assignee": {
                "member_id": m.id,
                "kind": m.member_kind,
                "ref": _member_label(m, email),
                "display_name": display_name,
                "agent_type": agent.agent_type if agent else None,
                # Model of record is WorkspaceMember.model (null = the CLI's own default).
                "model": agent.model if agent else None,
                "removed": bool(agent and agent.status == "removed"),
            },
            "note": a.note,
            "decline_reason": a.decline_reason,
            "requested_at": _iso(a.requested_at),
            "requested_by": a.requested_by,
            "responded_at": _iso(a.responded_at),
            "responded_by": a.responded_by,
            "started_at": _iso(a.started_at),
            "completed_at": _iso(a.completed_at),
            "last_transition_at": _iso(a.last_transition_at),
            "updated_at": _iso(a.updated_at),
            "stalled": is_stalled(a, now),
            "remind_count": a.remind_count or 0,
            "last_reminded_at": _iso(a.last_reminded_at),
            "escalated_at": _iso(a.escalated_at),
            "actions": _actions(db, ctx, project, a, m, can_edit, manage),
        })
    return out


def _response(db: Session, ctx: _Ctx, project: Project):
    return success_response({"phases": list(PHASES), "assignments": _serialize_all(db, ctx, project)})


def _transition(db: Session, a: ProjectAssignment, sources: tuple, target: str, values: dict) -> bool:
    """Conditional UPDATE: only from an expected source status. False = lost the race / wrong state."""
    now = _now()
    result = db.execute(
        update(ProjectAssignment)
        .where(ProjectAssignment.id == a.id, ProjectAssignment.status.in_(sources))
        .values(status=target, last_transition_at=now, updated_at=now,
                # any transition restarts the stall clock (prototype 3)
                last_reminded_at=None, remind_count=0, escalated_at=None, **values)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def compose(project: Project, a: ProjectAssignment, member: ProjectMember, lead: str) -> str:
    """Message body (without the @mention; delivery adds it). Agents get the
    X-Agent-Name curl lines for their own actions (decision 3)."""
    phase = f"{_PHASE_LABEL_JA.get(a.phase, a.phase)}（{a.phase}）"
    lines = [f"プロジェクト「{project.name}」の工程「{phase}」: {lead}"]
    if a.note:
        lines.append(f"補足: {a.note}")
    if member.member_kind == "agent":
        base = f"/v1/projects/{project.id}/assignments/{a.id}"
        hdr = f"-H \"X-Workspace-Token: $TOKEN\" -H \"X-Agent-Name: {member.agent_name}\" -H \"Content-Type: application/json\""
        body = f"-d '{{\"network\":\"{project.workspace_id}\"}}'"
        lines += [
            "操作（X-Agent-Name が必須）:",
            f"- 受諾: curl -X POST {hdr} {body} $API{base}/accept",
            f"- 辞退: curl -X POST {hdr} -d '{{\"network\":\"{project.workspace_id}\",\"reason\":\"理由\"}}' $API{base}/decline",
            f"- 着手: curl -X POST {hdr} {body} $API{base}/start",
            f"- 完了: curl -X POST {hdr} {body} $API{base}/complete",
        ]
    return "\n".join(lines)


def _notify(db: Session, ctx: _Ctx, project: Project, a: ProjectAssignment, member: ProjectMember, why: str):
    """The request notice (create / re-request / reassign), through the shared delivery path."""
    deliver(db, ctx.workspace, project, [member],
            compose(project, a, member, f"担当を{why}しました。受諾か辞退で返事をしてください。"),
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
    member = _member_in_project(db, project, body.member_id)
    if member is None:
        return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
    if db.execute(select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == project.id, ProjectAssignment.phase == body.phase)).first():
        return json_response(ResponseCode.CONFLICT, "This phase already has an assignment")
    a = ProjectAssignment(project_id=project.id, phase=body.phase, member_id=member.id, status="requested",
                          note=_clean_note(body.note), requested_by=ctx.viewer.label)
    db.add(a)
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
        if not can_manage(db, ctx, project):
            return json_response(ResponseCode.FORBIDDEN, MANAGE_HINT)
        member = _member_in_project(db, project, body.member_id)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
        # Reassign: back to requested, the previous assignee's record is cleared (decision 2).
        ok = _transition(db, a, ("requested", "accepted", "declined", "in_progress"), "requested", {
            "member_id": member.id, "requested_at": _now(), "requested_by": ctx.viewer.label,
            "responded_at": None, "responded_by": None, "started_at": None, "completed_at": None,
            "decline_reason": None,
        })
        if not ok:
            db.rollback()
            return json_response(ResponseCode.CONFLICT, "A finished assignment cannot be reassigned; reopen it first")
        reassigned_to = member
    if "note" in fields:
        db.execute(update(ProjectAssignment).where(ProjectAssignment.id == a.id)
                   .values(note=_clean_note(body.note), updated_at=_now())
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
    if action not in ASSIGNEE_ACTIONS and action not in OWNER_ACTIONS:
        return json_response(ResponseCode.NOT_FOUND, "Unknown action")
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    a = _get_assignment(db, project, assignment_id)
    if a is None:
        return json_response(ResponseCode.NOT_FOUND, "Assignment not found")
    member = db.get(ProjectMember, a.member_id)
    now = _now()
    if action in ASSIGNEE_ACTIONS:
        if not _caller_is(db, ctx, member):
            if ctx.viewer.machine:
                return json_response(ResponseCode.FORBIDDEN, IDENTIFY_HINT)
            return json_response(ResponseCode.FORBIDDEN, "Only the assignee can do this")
        sources, target = ASSIGNEE_ACTIONS[action]
        values = {}
        if action in ("accept", "decline"):
            values = {"responded_at": now, "responded_by": ctx.viewer.label}
        if action == "decline":
            values["decline_reason"] = _clean_note(body.reason)
        if action == "start":
            values = {"started_at": now}
        if action == "complete":
            values = {"completed_at": now}
    else:
        if not can_manage(db, ctx, project):
            return json_response(ResponseCode.FORBIDDEN, MANAGE_HINT)
        sources, target = OWNER_ACTIONS[action]
        if action == "rerequest":
            values = {"requested_at": now, "requested_by": ctx.viewer.label, "responded_at": None,
                      "responded_by": None, "decline_reason": None, "started_at": None, "completed_at": None}
        else:  # reopen
            values = {"completed_at": None}
    if not _transition(db, a, sources, target, values):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"Cannot {action} an assignment that is {a.status}")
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
    if not can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, MANAGE_HINT)
    db.delete(a)  # decision Q4: physical delete in prototype 2
    _touch(project)
    db.commit()
    return _response(db, ctx, project)
