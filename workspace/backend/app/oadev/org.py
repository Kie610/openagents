"""A project's organisation: roles in a tree, each with a representative (OAdev fork, U19; Kie 2026-11-29, k020).

    GET    /v1/projects/{id}/org?network=                                          the roles, the default template
    POST   /v1/projects/{id}/org/units {network, name, handle?, parent_id?, phase?, member_id?, position?}
    PATCH  /v1/projects/{id}/org/units/{uid} {network, name?, handle?, parent_id?, position?, member_id?}
    DELETE /v1/projects/{id}/org/units/{uid}?network=                              only a role with nothing under it
    POST   /v1/projects/{id}/org/template {network, representatives?: {key: member_id}}   the default shape

Settled with Kie (the recommended form of consults 1-3, T1-T4):
- A role always has a representative. A role bound to a phase reads it from that phase's assignment when there is
  one (the assignment stays the single source; reassign there); otherwise from the role's own member.
- The handle (what follows @) defaults to the name; unique in the project, and it may not be an agent's name or a
  person's mention key in the workspace (T1).
- `@<handle>` in a project channel reaches the representative only (T4): an agent is woken, a person is mentioned
  (their inbox, T2). With nobody usable on the role the post says so (T3) — app.oadev.routing records it.
- At most ORG_MAX_DEPTH levels; a role never moves under itself or its own roles.
- The default shape: the orchestrator (hearing) on top; design, implementation, test and research under it. New
  projects get it when the creator asks (POST /projects {org_template: true}); existing ones by this button. No
  backfill.
Rights: reading is the project's viewers; changes are the project's editors (owner, admin, token caller).
"""

import re
from typing import Dict, List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, WorkspaceMember
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.models import PHASES, OadevOrgUnit as Unit, Project, ProjectAssignment, ProjectMember
from app.oadev.projects_router import _can_edit, _is_uuid, _load_project, _touch, _viewer_user_id, router
from app.response import ResponseCode, json_response, success_response

ORG_MAX_DEPTH = 5
MAX_NAME = 40
HANDLE_RE = re.compile(r"^[^\s@`]{1,32}$")
RESERVED = {"all", "here", "everyone", "channel"}

DEFAULT_TEMPLATE = [
    {"key": "orchestrator", "name": "オーケストレーター", "phase": "hearing", "parent": None},
    {"key": "design", "name": "設計", "phase": "design", "parent": "orchestrator"},
    {"key": "implementation", "name": "実装", "phase": "implementation", "parent": "orchestrator"},
    {"key": "test", "name": "テスト", "phase": "test", "parent": "orchestrator"},
    {"key": "research", "name": "調査", "phase": "research", "parent": "orchestrator"},
]


class UnitCreate(BaseModel):
    network: str
    name: str
    handle: Optional[str] = None
    parent_id: Optional[str] = None
    phase: Optional[str] = None
    member_id: Optional[str] = None
    position: Optional[int] = None


class UnitPatch(BaseModel):
    network: str
    name: Optional[str] = None
    handle: Optional[str] = None
    parent_id: Optional[str] = None
    position: Optional[int] = None
    member_id: Optional[str] = None


class TemplateApply(BaseModel):
    network: str
    representatives: Optional[Dict[str, str]] = None


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _units(db: Session, project_id: str) -> List[Unit]:
    return db.execute(select(Unit).where(Unit.project_id == project_id)
                      .order_by(Unit.position, Unit.created_at)).scalars().all()


def _assignment_members(db: Session, project_id: str) -> Dict[str, str]:
    return {p: m for p, m in db.execute(select(ProjectAssignment.phase, ProjectAssignment.member_id)
                                        .where(ProjectAssignment.project_id == project_id)).all()}


def representative_id(unit: Unit, by_phase: Dict[str, str]) -> Optional[str]:
    """The representative's member id: the phase's assignee when the phase is assigned, else the role's member."""
    if unit.phase and by_phase.get(unit.phase):
        return by_phase[unit.phase]
    return unit.member_id


def people(db: Session, workspace_id, member_ids) -> Dict[str, dict]:
    """member id → {member_id, kind, ref, label, usable} (an agent removed from the workspace is not usable)."""
    ids = [m for m in set(member_ids) if m]
    if not ids:
        return {}
    rows = db.execute(select(ProjectMember, User.email, User.display_name)
                      .outerjoin(User, User.id == ProjectMember.user_id)
                      .where(ProjectMember.id.in_(ids))).all()
    agents = {w.agent_name: w for w in db.execute(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id)).scalars().all()}
    out = {}
    for m, email, display_name in rows:
        if m.member_kind == "agent":
            a = agents.get(m.agent_name)
            out[m.id] = {"member_id": m.id, "kind": "agent", "ref": m.agent_name,
                         "label": (a.display_name if a is not None and getattr(a, "display_name", None) else m.agent_name),
                         "usable": a is not None and a.status != "removed"}
        else:
            out[m.id] = {"member_id": m.id, "kind": "human", "ref": email, "label": display_name or email or "",
                         "usable": bool(email)}
    return out


def _serialize(db: Session, project: Project, units: List[Unit]) -> List[dict]:
    by_phase = _assignment_members(db, project.id)
    status = {p: s for p, s in db.execute(select(ProjectAssignment.phase, ProjectAssignment.status)
                                          .where(ProjectAssignment.project_id == project.id)).all()}
    reps = {u.id: representative_id(u, by_phase) for u in units}
    who = people(db, project.workspace_id, reps.values())
    return [{"id": u.id, "parent_id": u.parent_id, "name": u.name, "handle": u.handle, "position": u.position,
             "phase": u.phase, "template_key": u.template_key,
             "representative": who.get(reps[u.id]),
             "representative_from": "assignment" if u.phase and by_phase.get(u.phase) else "role",
             "assignment_status": status.get(u.phase) if u.phase else None}
            for u in units]


def _response(db: Session, ctx, project: Project):
    units = _units(db, project.id)
    return success_response({
        "units": _serialize(db, project, units), "max_depth": ORG_MAX_DEPTH, "phases": list(PHASES),
        "can_edit": _can_edit(db, ctx, project),
        "template": {"key": "default", "units": DEFAULT_TEMPLATE, "applicable": not units},
    })


def _depth(units: List[Unit], uid: Optional[str]) -> int:
    by = {u.id: u for u in units}
    d, cur, seen = 0, by.get(uid) if uid else None, set()
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        d += 1
        cur = by.get(cur.parent_id) if cur.parent_id else None
    return d


def _subtree(units: List[Unit], uid: str) -> set:
    out, grew = {uid}, True
    while grew:
        grew = False
        for u in units:
            if u.parent_id in out and u.id not in out:
                out.add(u.id)
                grew = True
    return out


def _height(units: List[Unit], uid: str) -> int:
    kids = [u for u in units if u.parent_id == uid]
    return 1 + (max(_height(units, k.id) for k in kids) if kids else 0)


def handle_problem(db: Session, project: Project, handle: str, *, skip_id: Optional[str] = None) -> Optional[str]:
    """Why a handle cannot be used (None = it can): its form, a role of this project, an agent, a person (T1)."""
    if not HANDLE_RE.match(handle or ""):
        return "A handle is one word (no spaces or @), at most 32 characters"
    low = handle.lower()
    from app.oadev.routing import all_agents_tokens
    if low in RESERVED or low in all_agents_tokens():
        return f"@{handle} is reserved"
    q = select(Unit.id).where(Unit.project_id == project.id, func.lower(Unit.handle) == low)
    if skip_id:
        q = q.where(Unit.id != skip_id)
    if db.execute(q).first():
        return f"Another role in this project is already called @{handle}"
    agents = db.execute(select(WorkspaceMember.agent_name).where(
        WorkspaceMember.workspace_id == project.workspace_id)).scalars().all()
    if any((a or "").lower() == low for a in agents):
        return f"@{handle} is an agent's name"
    from app.services.push import _workspace_human_keys
    if low in {k.lower() for k in _workspace_human_keys(db, str(project.workspace_id))}:
        return f"@{handle} already calls a person"
    return None


def _clean_name(name: Optional[str]) -> Optional[str]:
    n = (name or "").strip()
    return n if n and len(n) <= MAX_NAME else None


def _caller_member(db: Session, ctx, project: Project) -> Optional[ProjectMember]:
    if ctx.viewer.is_agent and ctx.viewer.agent_name:
        return db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                      ProjectMember.agent_name == ctx.viewer.agent_name)).scalar_one_or_none()
    uid = _viewer_user_id(db, ctx)
    if uid is None:
        return None
    return db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                  ProjectMember.user_id == uid)).scalar_one_or_none()


def _unit(db: Session, project: Project, uid: str) -> Optional[Unit]:
    if not _is_uuid(uid):
        return None
    return db.execute(select(Unit).where(Unit.id == uid, Unit.project_id == project.id)).scalar_one_or_none()


def _fields(u: Unit) -> dict:
    return {"name": u.name, "handle": u.handle, "parent_id": u.parent_id, "phase": u.phase, "member_id": u.member_id,
            "position": u.position}


def apply_template(db: Session, ctx, project: Project, representatives: Optional[Dict[str, str]] = None):
    """Make the default shape (the caller commits). Returns (units, error message)."""
    if _units(db, project.id):
        return None, "This project already has an organisation"
    reps = representatives or {}
    by_phase = _assignment_members(db, project.id)
    mine = _caller_member(db, ctx, project)
    chosen, missing = {}, []
    for t in DEFAULT_TEMPLATE:
        mid = reps.get(t["key"])
        if mid:
            m = wi.member_in_project(db, project, mid)
            if m is None:
                return None, f"representatives.{t['key']} must be a member of this project"
            chosen[t["key"]] = m.id
        elif by_phase.get(t["phase"]):
            chosen[t["key"]] = by_phase[t["phase"]]
        elif mine is not None:
            chosen[t["key"]] = mine.id
        else:
            missing.append(t["key"])
    if missing:
        return None, f"Each role needs a representative: {', '.join(missing)}"
    for t in DEFAULT_TEMPLATE:
        problem = handle_problem(db, project, t["name"])
        if problem:
            return None, problem
    made: Dict[str, Unit] = {}
    for i, t in enumerate(DEFAULT_TEMPLATE):
        u = Unit(project_id=project.id, parent_id=made[t["parent"]].id if t["parent"] else None, name=t["name"],
                 handle=t["name"], position=i, phase=t["phase"], member_id=chosen[t["key"]], template_key=t["key"],
                 created_by=ctx.viewer.label)
        db.add(u)
        db.flush()
        made[t["key"]] = u
        audit.record(db, ctx, "org.unit.create", "org_unit", u.id, project_id=project.id,
                     diff=audit.created(_fields(u)), reason="template default")
    return list(made.values()), None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/org")
def get_org(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return _response(db, ctx, project)


@router.post("/projects/{project_id}/org/units")
def create_unit(project_id: str, body: UnitCreate, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    name = _clean_name(body.name)
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {MAX_NAME} chars)")
    handle = (body.handle or name).strip()
    problem = handle_problem(db, project, handle)
    if problem:
        return json_response(ResponseCode.CONFLICT if "already" in problem or "name" in problem else ResponseCode.BAD_REQUEST, problem)
    units = _units(db, project.id)
    if body.parent_id is not None and _unit(db, project, body.parent_id) is None:
        return json_response(ResponseCode.BAD_REQUEST, "parent_id must be a role of this project")
    if _depth(units, body.parent_id) + 1 > ORG_MAX_DEPTH:
        return json_response(ResponseCode.BAD_REQUEST, f"An organisation is at most {ORG_MAX_DEPTH} levels deep")
    if body.phase is not None:
        if body.phase not in PHASES:
            return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
        if any(u.phase == body.phase for u in units):
            return json_response(ResponseCode.CONFLICT, "Another role is already bound to this phase")
    by_phase = _assignment_members(db, project.id)
    if body.member_id:
        m = wi.member_in_project(db, project, body.member_id)
        if m is None:
            return json_response(ResponseCode.BAD_REQUEST, "member_id must be a member of this project")
        mid = m.id
    elif body.phase and by_phase.get(body.phase):
        mid = by_phase[body.phase]
    else:
        return json_response(ResponseCode.BAD_REQUEST, "A role needs a representative (member_id)")
    position = body.position if body.position is not None else \
        1 + max([u.position for u in units if u.parent_id == body.parent_id] or [-1])
    u = Unit(project_id=project.id, parent_id=body.parent_id, name=name, handle=handle, position=position,
             phase=body.phase, member_id=mid, created_by=ctx.viewer.label)
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Another role has this handle or phase")
    audit.record(db, ctx, "org.unit.create", "org_unit", u.id, project_id=project.id, diff=audit.created(_fields(u)))
    from app.oadev import infonotes
    infonotes.role_assigned(db, ctx, project, u, db.get(ProjectMember, mid))   # N2: the representative hears it
    _touch(project)
    db.commit()
    return _response(db, ctx, project)


@router.patch("/projects/{project_id}/org/units/{unit_id}")
def update_unit(project_id: str, unit_id: str, body: UnitPatch, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    u = _unit(db, project, unit_id)
    if u is None:
        return json_response(ResponseCode.NOT_FOUND, "Role not found")
    fields = body.model_fields_set
    before = _fields(u)
    if "name" in fields:
        name = _clean_name(body.name)
        if not name:
            return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {MAX_NAME} chars)")
        u.name = name
    if "handle" in fields:
        handle = (body.handle or "").strip()
        if handle != u.handle:
            problem = handle_problem(db, project, handle, skip_id=u.id)
            if problem:
                return json_response(ResponseCode.CONFLICT if "already" in problem or "name" in problem else ResponseCode.BAD_REQUEST, problem)
            u.handle = handle
    if "parent_id" in fields and body.parent_id != u.parent_id:
        units = _units(db, project.id)
        if body.parent_id is not None:
            if _unit(db, project, body.parent_id) is None:
                return json_response(ResponseCode.BAD_REQUEST, "parent_id must be a role of this project")
            if body.parent_id in _subtree(units, u.id):
                return json_response(ResponseCode.BAD_REQUEST, "A role cannot move under itself or its own roles")
        if _depth(units, body.parent_id) + _height(units, u.id) > ORG_MAX_DEPTH:
            return json_response(ResponseCode.BAD_REQUEST, f"An organisation is at most {ORG_MAX_DEPTH} levels deep")
        u.parent_id = body.parent_id
    if "position" in fields and body.position is not None:
        u.position = body.position
    if "member_id" in fields:
        if u.phase and _assignment_members(db, project.id).get(u.phase):
            return json_response(ResponseCode.CONFLICT,
                                 "This role follows its phase's assignment; reassign the phase instead")
        m = wi.member_in_project(db, project, body.member_id)
        if m is None:
            return json_response(ResponseCode.BAD_REQUEST, "A role needs a representative who is a member of this project")
        if u.member_id != m.id:
            from app.oadev import infonotes
            infonotes.role_assigned(db, ctx, project, u, m)   # N2: the new representative hears it
        u.member_id = m.id
    after = _fields(u)
    diff = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
    if diff:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return json_response(ResponseCode.CONFLICT, "Another role has this handle")
        audit.record(db, ctx, "org.unit.update", "org_unit", u.id, project_id=project.id, diff=diff)
        _touch(project)
        db.commit()
    return _response(db, ctx, project)


@router.delete("/projects/{project_id}/org/units/{unit_id}")
def delete_unit(project_id: str, unit_id: str, network: str = Query(...), db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    u = _unit(db, project, unit_id)
    if u is None:
        return json_response(ResponseCode.NOT_FOUND, "Role not found")
    if db.execute(select(Unit.id).where(Unit.parent_id == u.id)).first():
        return json_response(ResponseCode.CONFLICT, "This role still has roles under it; move or remove them first")
    audit.record(db, ctx, "org.unit.delete", "org_unit", u.id, project_id=project.id, diff=audit.removed(_fields(u)))
    db.delete(u)
    _touch(project)
    db.commit()
    return _response(db, ctx, project)


@router.post("/projects/{project_id}/org/template")
def apply_default(project_id: str, body: TemplateApply, db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    made, problem = apply_template(db, ctx, project, body.representatives)
    if problem:
        db.rollback()
        code = ResponseCode.CONFLICT if "already" in problem or "name" in problem or "calls" in problem \
            else ResponseCode.BAD_REQUEST
        return json_response(code, problem)
    _touch(project)
    db.commit()
    return _response(db, ctx, project)


# ---------------------------------------------------------------------------
# Team mentions (used by app.oadev.routing and the routing preview)
# ---------------------------------------------------------------------------

def team_mentions(db: Session, channel, content: str) -> List[dict]:
    """The roles a post calls with @<handle> in a project channel, each with its representative (or None).
    Matching is upstream's mention matcher (CJK text need not put spaces around a mention)."""
    if "@" not in (content or ""):
        return []
    from app.mods.workspace_mod import _explicit_human_mentions
    from app.oadev.models import ProjectChannel
    pids = [p for (p,) in db.execute(select(ProjectChannel.project_id).where(
        ProjectChannel.channel_id == channel.id)).all()]
    if not pids:
        return []
    units = db.execute(select(Unit).where(Unit.project_id.in_(pids))).scalars().all()
    if not units:
        return []
    called = set(_explicit_human_mentions(content, [u.handle for u in units]))
    hit = [u for u in units if u.handle in called]
    if not hit:
        return []
    by_phase: Dict[str, Dict[str, str]] = {}
    for pid in {u.project_id for u in hit}:
        by_phase[pid] = _assignment_members(db, pid)
    reps = {u.id: representative_id(u, by_phase[u.project_id]) for u in hit}
    who = people(db, channel.workspace_id, reps.values())
    out = []
    for u in sorted(hit, key=lambda x: (x.position, x.name)):
        r = who.get(reps[u.id])
        out.append({"unit_id": u.id, "project_id": u.project_id, "name": u.name, "handle": u.handle,
                    "representative": ({"kind": r["kind"], "ref": r["ref"], "label": r["label"]}
                                       if r and r["usable"] else None)})
    return out
