"""Projects API (OAdev fork, prototype 1).

    GET    /v1/projects?network=                                   view
    POST   /v1/projects {network, name, code_location?}            any workspace member → creator becomes owner
    GET    /v1/projects/{id}?network=                              view
    PATCH  /v1/projects/{id} {network, name?, code_location?, brief_channel?, status?}   edit
    POST   /v1/projects/{id}/members {network, kind, ref, role?}   edit
    DELETE /v1/projects/{id}/members/{kind}/{ref}?network=         edit
    POST   /v1/projects/{id}/channels {network, channel}           edit
    DELETE /v1/projects/{id}/channels/{channel}?network=           edit

view   = workspace viewer or above (guests excluded), or a workspace-token caller.
create = workspace member or above, or a workspace-token caller.
edit   = workspace admin/owner, a project owner, or a workspace-token caller
         (agents may write; the token is the workspace's machine credential).

Members: kind "human" takes ref = email or users.id; kind "agent" takes
ref = agent_name, which must be an active (not removed) agent of the
workspace. Removed agents never count toward "at least one owner".
Malformed ids are rejected as not found / bad request (never a DB error).
Channels are addressed by name and stored by channels.id. Channels the
caller cannot see are omitted from responses so their names do not leak.
"""

import logging
import re
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import Channel, ChannelBrief, User, WorkspaceMember
from app.oadev import audit
from app.oadev.models import (
    MEMBER_ROLES, PROJECT_STATUSES, UNFINISHED, Project, ProjectAssignment, ProjectChannel, ProjectMember,
    ProjectTask, _now,
)
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _Ctx, _is_workspace_member, _load, _norm
from app.services.access_model import can_view_channel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["projects"])

_MAX_NAME = 120
# U11-5: the short label under the icon in the rail (it is drawn about 8 characters wide)
MAX_LABEL = 12
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def clean_icon(value) -> tuple:
    """(icon | None, error | None): {emoji, color}: emoji a short symbol (1–16 characters, no spaces),
    color "#rrggbb"; null or {} clears it (the default icon)."""
    if not value:
        return None, None
    if not isinstance(value, dict) or set(value) - {"emoji", "color"}:
        return None, "icon takes {emoji, color}"
    emoji, color = str(value.get("emoji") or "").strip(), str(value.get("color") or "").strip()
    if not (1 <= len(emoji) <= 16) or any(ch.isspace() or ord(ch) < 32 for ch in emoji):
        return None, "icon.emoji must be 1-16 characters without spaces"
    if not _HEX.match(color):
        return None, "icon.color must be #rrggbb"
    return {"emoji": emoji, "color": color.lower()}, None
_MAX_LOCATION = 1000


class ProjectCreate(BaseModel):
    network: str
    name: str
    code_location: Optional[str] = None
    # prototype 13 §11: also make #全体 (the brief) and #通知 (notifications)
    create_channels: bool = False
    # U19: also make the default organisation (the creator represents every role until changed)
    org_template: bool = False


class ProjectPatch(BaseModel):
    network: str
    name: Optional[str] = None
    code_location: Optional[str] = None
    # channel name; "" clears it
    brief_channel: Optional[str] = None
    # prototype 13 §11: notification channel name; "" clears it (back to the brief)
    notify_channel: Optional[str] = None
    status: Optional[str] = None
    # U3: the project's repositories (["owner/name"]) and Kanban WIP limits ({status: n})
    repos: Optional[list] = None
    wip_limits: Optional[dict] = None
    # N3 (N-b): what #通知 carries — {"action", "closing", "done", "approval_result"}: bool; null = the defaults
    notify_settings: Optional[dict] = None
    # U11-5: {emoji, color} or null (back to the default); the rail label, "" or null clears it
    icon: Optional[dict] = None
    label: Optional[str] = None


class MemberAdd(BaseModel):
    network: str
    kind: str
    ref: str
    role: Optional[str] = "member"


class ChannelLink(BaseModel):
    network: str
    channel: str


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------

def _token_caller(ctx: _Ctx) -> bool:
    """Workspace-token callers: legacy machine or an agent identity."""
    return ctx.viewer.machine or ctx.viewer.is_agent


def _can_view(ctx: _Ctx) -> bool:
    # Guests only see what is shared with them; project lists expose code
    # locations and member emails, so they stay out.
    return _token_caller(ctx) or role_at_least(ctx.role, "viewer")


def _can_create(ctx: _Ctx) -> bool:
    return _token_caller(ctx) or role_at_least(ctx.role, "member")


def _is_uuid(value: Optional[str]) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _viewer_user_id(db: Session, ctx: _Ctx) -> Optional[str]:
    if not ctx.viewer.email:
        return None
    return db.execute(select(User.id).where(User.email == ctx.viewer.email)).scalar_one_or_none()


def _is_project_owner(db: Session, ctx: _Ctx, project: Project) -> bool:
    uid = _viewer_user_id(db, ctx)
    if uid is None:
        return False
    return db.execute(
        select(ProjectMember.id).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == uid,
            ProjectMember.role == "owner",
        )
    ).first() is not None


def _can_edit(db: Session, ctx: _Ctx, project: Project) -> bool:
    return _token_caller(ctx) or ctx.is_admin or _is_project_owner(db, ctx, project)


def _load_view(db, network, token, authorization):
    ctx, err = _load(db, network, token, authorization)
    if err:
        return None, err
    if not _can_view(ctx):
        return None, json_response(ResponseCode.FORBIDDEN, "Only workspace members can see projects")
    return ctx, None


def _get_project(db: Session, ctx: _Ctx, project_id: str) -> Optional[Project]:
    if not _is_uuid(project_id):
        return None
    return db.execute(
        select(Project).where(Project.id == project_id, Project.workspace_id == ctx.workspace.id)
    ).scalar_one_or_none()


def _load_project(db, network, token, authorization, project_id, *, edit=False):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, err
    project = _get_project(db, ctx, project_id)
    if project is None:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Project not found")
    if edit and not _can_edit(db, ctx, project):
        return None, None, json_response(ResponseCode.FORBIDDEN, "Only a project owner or workspace admin can change this project")
    return ctx, project, None


# ---------------------------------------------------------------------------
# Lookups and serialization
# ---------------------------------------------------------------------------

def _valid_name(name: Optional[str]) -> Optional[str]:
    n = (name or "").strip()
    if not n or len(n) > _MAX_NAME:
        return None
    return n


def _clean_location(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v[:_MAX_LOCATION] or None


def _channel_by_name(db: Session, ctx: _Ctx, name: str) -> Optional[Channel]:
    return db.execute(
        select(Channel).where(
            Channel.workspace_id == ctx.workspace.id,
            Channel.name == (name or "").strip(),
            Channel.status != "deleted",
        )
    ).scalar_one_or_none()


def _visible_channel(db: Session, ctx: _Ctx, channel: Optional[Channel]) -> bool:
    return channel is not None and channel.status != "deleted" and can_view_channel(db, ctx.wid, ctx.viewer, channel)


def _serialize_channel(ch: Channel) -> dict:
    return {
        "id": ch.id,
        "name": ch.name,
        "title": ch.title,
        "is_channel": bool(ch.is_channel),
        "visibility": ch.visibility,
        "status": ch.status,
    }


def _project_channels(db: Session, ctx: _Ctx, project: Project) -> list:
    rows = db.execute(
        select(Channel)
        .join(ProjectChannel, ProjectChannel.channel_id == Channel.id)
        .where(ProjectChannel.project_id == project.id, Channel.status != "deleted")
        .order_by(ProjectChannel.created_at)
    ).scalars().all()
    return [ch for ch in rows if can_view_channel(db, ctx.wid, ctx.viewer, ch)]


def _project_members(db: Session, project: Project) -> list:
    rows = db.execute(
        select(ProjectMember, User.email, User.display_name)
        .outerjoin(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project.id)
        .order_by(ProjectMember.created_at)
    ).all()
    out = []
    for m, email, display_name in rows:
        if m.member_kind == "human":
            out.append({"id": m.id, "kind": "human", "ref": email, "user_id": m.user_id, "email": email,
                        "display_name": display_name, "role": m.role})
        else:
            out.append({"id": m.id, "kind": "agent", "ref": m.agent_name, "agent_name": m.agent_name,
                        "role": m.role})
    return out


def _brief(db: Session, ctx: _Ctx, project: Project) -> Optional[dict]:
    if not project.brief_channel_id:
        return None
    ch = db.get(Channel, project.brief_channel_id)
    if not _visible_channel(db, ctx, ch):
        return None
    b = db.execute(
        select(ChannelBrief).where(ChannelBrief.workspace_id == ctx.workspace.id, ChannelBrief.channel_name == ch.name)
    ).scalar_one_or_none()
    data = {"channel": ch.name}
    if b is not None:
        data.update({
            "objective": b.objective, "owner": b.owner, "latest_result": b.latest_result,
            "open_questions": b.open_questions or [], "next_step": b.next_step,
            "updated_at": b.updated_at.isoformat() if b.updated_at else None,
        })
    return data


def _notify_name(db: Session, ctx: _Ctx, project: Project) -> Optional[str]:
    ch = db.get(Channel, project.notify_channel_id) if project.notify_channel_id else None
    return ch.name if _visible_channel(db, ctx, ch) else None


def _notify_settings(project: Project) -> dict:
    from app.oadev.delivery import notify_settings
    return notify_settings(project)


def _serialize(db: Session, ctx: _Ctx, project: Project, *, detail: bool = False) -> dict:
    brief_ch = db.get(Channel, project.brief_channel_id) if project.brief_channel_id else None
    data = {
        "id": project.id,
        "name": project.name,
        "icon": project.icon or None,
        "label": project.label or None,
        "code_location": project.code_location,
        "status": project.status,
        "brief_channel": brief_ch.name if _visible_channel(db, ctx, brief_ch) else None,
        "notify_channel": _notify_name(db, ctx, project),
        "repos": list(project.repos or []),
        "wip_limits": dict(project.wip_limits or {}),
        "notify_settings": _notify_settings(project),
        "created_by": project.created_by,
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "updated_at": project.updated_at.isoformat() if project.updated_at else None,
        "can_edit": _can_edit(db, ctx, project),
    }
    members = _project_members(db, project)
    channels = _project_channels(db, ctx, project)
    if detail:
        data["members"] = members
        data["channels"] = [_serialize_channel(ch) for ch in channels]
        data["brief"] = _brief(db, ctx, project)
    else:
        data["member_count"] = len(members)
        data["channel_count"] = len(channels)
    return data


def _serialize_many(db: Session, ctx: _Ctx, projects: list) -> list:
    """The list form of _serialize for many projects at once (speed-up, Kie 2026-11-30): a fixed number of queries
    instead of about ten per project. Channel visibility is the viewer's hidden-channel set (upstream's list rule,
    cached), which is what can_view_channel decides for a listing."""
    if not projects:
        return []
    from app.services.access_model import hidden_channel_names
    ids = [p.id for p in projects]
    hidden = hidden_channel_names(db, ctx.wid, ctx.viewer)

    def visible(ch) -> bool:
        return ch is not None and ch.status != "deleted" and ch.name not in hidden

    by_project: dict = {}
    for pid, ch in db.execute(select(ProjectChannel.project_id, Channel)
                              .join(Channel, Channel.id == ProjectChannel.channel_id)
                              .where(ProjectChannel.project_id.in_(ids), Channel.status != "deleted")).all():
        by_project.setdefault(pid, []).append(ch)
    named = {cid for p in projects for cid in (p.brief_channel_id, p.notify_channel_id) if cid}
    chans = {c.id: c for c in db.execute(select(Channel).where(Channel.id.in_(named))).scalars()} if named else {}
    members = dict(db.execute(select(ProjectMember.project_id, func.count(ProjectMember.id))
                              .where(ProjectMember.project_id.in_(ids)).group_by(ProjectMember.project_id)).all())
    every = _token_caller(ctx) or ctx.is_admin
    owned: set = set()
    if not every:
        uid = _viewer_user_id(db, ctx)
        if uid is not None:
            owned = set(db.execute(select(ProjectMember.project_id).where(
                ProjectMember.project_id.in_(ids), ProjectMember.user_id == uid, ProjectMember.role == "owner")).scalars())
    out = []
    for p in projects:
        brief, notify = chans.get(p.brief_channel_id), chans.get(p.notify_channel_id)
        out.append({
            "id": p.id, "name": p.name, "icon": p.icon or None, "label": p.label or None,
            "code_location": p.code_location, "status": p.status,
            "brief_channel": brief.name if visible(brief) else None,
            "notify_channel": notify.name if visible(notify) else None,
            "repos": list(p.repos or []), "wip_limits": dict(p.wip_limits or {}),
            "notify_settings": _notify_settings(p),
            "created_by": p.created_by,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            "can_edit": every or p.id in owned,
            "member_count": members.get(p.id, 0),
            "channel_count": sum(1 for ch in by_project.get(p.id, []) if visible(ch)),
        })
    return out


def _resolve_human(db: Session, ctx: _Ctx, ref: str) -> Optional[User]:
    """A workspace member's User row, by email or users.id."""
    ref = (ref or "").strip()
    if "@" in ref:
        email = _norm(ref)
        if not email or not _is_workspace_member(db, ctx.workspace, email):
            return None
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:  # legacy creator/collaborator without an account row yet
            user = User(email=email)
            db.add(user)
            db.flush()
        return user
    user = db.get(User, ref) if _is_uuid(ref) else None
    if user is None or not _is_workspace_member(db, ctx.workspace, _norm(user.email)):
        return None
    return user


def _agent_in_workspace(db: Session, ctx: _Ctx, agent_name: str) -> bool:
    """An active agent of this workspace (removed agents are excluded, as in
    sharing._get_agent)."""
    return db.execute(
        select(WorkspaceMember.agent_name).where(
            WorkspaceMember.workspace_id == ctx.workspace.id,
            WorkspaceMember.agent_name == agent_name,
            WorkspaceMember.status != "removed",
        )
    ).first() is not None


def _find_member(db: Session, ctx: _Ctx, project: Project, kind: str, ref: str) -> Optional[ProjectMember]:
    q = select(ProjectMember).where(ProjectMember.project_id == project.id, ProjectMember.member_kind == kind)
    if kind == "agent":
        q = q.where(ProjectMember.agent_name == ref)
    else:
        if "@" in ref:
            uid = db.execute(select(User.id).where(User.email == _norm(ref))).scalar_one_or_none()
        else:
            uid = ref if _is_uuid(ref) else None
        if uid is None:
            return None
        q = q.where(ProjectMember.user_id == uid)
    return db.execute(q).scalar_one_or_none()


def _effective_owner_ids(db: Session, project: Project) -> set:
    """Owners that can actually act: people, and agents still active in the
    workspace. A removed agent left as owner must not satisfy the minimum."""
    rows = db.execute(
        select(ProjectMember.id, ProjectMember.member_kind, ProjectMember.agent_name).where(
            ProjectMember.project_id == project.id, ProjectMember.role == "owner")
    ).all()
    active_agents = set(db.execute(
        select(WorkspaceMember.agent_name).where(
            WorkspaceMember.workspace_id == project.workspace_id,
            WorkspaceMember.status != "removed",
        )
    ).scalars().all())
    return {mid for mid, kind, agent in rows if kind == "human" or agent in active_agents}


def _is_last_owner(db: Session, project: Project, member: ProjectMember) -> bool:
    """Would dropping this member's ownership leave no effective owner?"""
    owners = _effective_owner_ids(db, project)
    return member.id in owners and len(owners) <= 1


def _touch(project: Project):
    project.updated_at = _now()


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@router.get("/projects")
def list_projects(
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    projects = db.execute(
        select(Project).where(Project.workspace_id == ctx.workspace.id).order_by(Project.created_at)
    ).scalars().all()
    return success_response({"projects": _serialize_many(db, ctx, projects)})


@router.post("/projects")
def create_project(
    body: ProjectCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _can_create(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only workspace members can create projects")
    name = _valid_name(body.name)
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {_MAX_NAME} chars)")
    if db.execute(select(Project.id).where(Project.workspace_id == ctx.workspace.id, Project.name == name)).first():
        return json_response(ResponseCode.CONFLICT, "A project with this name already exists")
    project = Project(
        workspace_id=ctx.workspace.id, name=name, code_location=_clean_location(body.code_location),
        status="active", created_by=ctx.viewer.label,
    )
    db.add(project)
    db.flush()
    # The creator owns it: a person by account, an agent by name.
    if ctx.viewer.email:
        user = _resolve_human(db, ctx, ctx.viewer.email)
        if user is not None:
            db.add(ProjectMember(project_id=project.id, member_kind="human", user_id=user.id, role="owner"))
    elif ctx.viewer.is_agent and ctx.viewer.agent_name and _agent_in_workspace(db, ctx, ctx.viewer.agent_name):
        db.add(ProjectMember(project_id=project.id, member_kind="agent", agent_name=ctx.viewer.agent_name, role="owner"))
    audit.record(db, ctx, "project.create", "project", project.id, project_id=project.id,
                 diff=audit.created({"name": name, "code_location": project.code_location, "status": "active"}))
    if body.create_channels:
        from app.oadev.taskchannels import create_project_channels
        create_project_channels(db, ctx, project)
    if body.org_template:
        db.flush()
        from app.oadev.org import apply_template
        apply_template(db, ctx, project)   # best effort: without a creator member there is no one to represent the roles
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "A project with this name already exists")
    return success_response(_serialize(db, ctx, project, detail=True))


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return success_response(_serialize(db, ctx, project, detail=True))


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str,
    body: ProjectPatch,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    fields = body.model_fields_set
    before = {"name": project.name, "code_location": project.code_location, "status": project.status,
              "brief_channel_id": project.brief_channel_id, "notify_channel_id": project.notify_channel_id}
    if "name" in fields:
        name = _valid_name(body.name)
        if not name:
            return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {_MAX_NAME} chars)")
        clash = db.execute(select(Project.id).where(
            Project.workspace_id == ctx.workspace.id, Project.name == name, Project.id != project.id)).first()
        if clash:
            return json_response(ResponseCode.CONFLICT, "A project with this name already exists")
        project.name = name
    if "code_location" in fields:
        project.code_location = _clean_location(body.code_location)
    if "status" in fields:
        if body.status not in PROJECT_STATUSES:
            return json_response(ResponseCode.BAD_REQUEST, f"status must be one of {', '.join(PROJECT_STATUSES)}")
        project.status = body.status
    if "brief_channel" in fields:
        if not body.brief_channel:
            project.brief_channel_id = None
        else:
            ch = _channel_by_name(db, ctx, body.brief_channel)
            if not _visible_channel(db, ctx, ch):
                return json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
            linked = db.execute(select(ProjectChannel.channel_id).where(
                ProjectChannel.project_id == project.id, ProjectChannel.channel_id == ch.id)).first()
            if not linked:
                return json_response(ResponseCode.BAD_REQUEST, "The brief channel must be linked to the project first")
            project.brief_channel_id = ch.id
    if "notify_channel" in fields:
        if not body.notify_channel:
            project.notify_channel_id = None
        else:
            ch = _channel_by_name(db, ctx, body.notify_channel)
            if not _visible_channel(db, ctx, ch):
                return json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
            linked = db.execute(select(ProjectChannel.channel_id).where(
                ProjectChannel.project_id == project.id, ProjectChannel.channel_id == ch.id)).first()
            if not linked:
                return json_response(ResponseCode.BAD_REQUEST, "The notification channel must be linked to the project first")
            project.notify_channel_id = ch.id
    before.update(repos=list(project.repos or []), wip_limits=dict(project.wip_limits or {}))
    if "repos" in fields:
        from app.oadev.issues import MAX_REPOS, clean_repo
        repos = [clean_repo(r) for r in (body.repos or [])]
        if any(r is None for r in repos) or len(repos) > MAX_REPOS:
            return json_response(ResponseCode.BAD_REQUEST, f"repos must be up to {MAX_REPOS} owner/name entries")
        project.repos = list(dict.fromkeys(repos)) or None
    if "wip_limits" in fields:
        limits = body.wip_limits or {}
        ok = all(k in ("requested", "accepted", "in_progress") and isinstance(v, int) and not isinstance(v, bool)
                 and 1 <= v <= 999 for k, v in limits.items())
        if not ok:
            return json_response(ResponseCode.BAD_REQUEST, "wip_limits takes requested / accepted / in_progress → 1..999")
        project.wip_limits = dict(limits) or None
    before.update(notify_settings=_notify_settings(project))
    if "notify_settings" in fields:
        from app.oadev.delivery import NOTIFY_DEFAULTS
        got = body.notify_settings or {}
        if not all(k in NOTIFY_DEFAULTS and isinstance(v, bool) for k, v in got.items()):
            return json_response(ResponseCode.BAD_REQUEST,
                                 "notify_settings takes " + " / ".join(NOTIFY_DEFAULTS) + " → true / false")
        project.notify_settings = {**_notify_settings(project), **got} if got else None
    before.update(icon=dict(project.icon or {}), label=project.label)
    if "icon" in fields:
        icon, why = clean_icon(body.icon)
        if why:
            return json_response(ResponseCode.BAD_REQUEST, why)
        project.icon = icon
    if "label" in fields:
        label = (body.label or "").strip()
        if len(label) > MAX_LABEL:
            return json_response(ResponseCode.BAD_REQUEST, f"label is up to {MAX_LABEL} characters")
        project.label = label or None
    diff = audit.changes(before, {"name": project.name, "code_location": project.code_location,
                                  "icon": dict(project.icon or {}), "label": project.label,
                                  "status": project.status, "brief_channel_id": project.brief_channel_id,
                                  "notify_channel_id": project.notify_channel_id,
                                  "repos": list(project.repos or []), "wip_limits": dict(project.wip_limits or {}),
                                  "notify_settings": _notify_settings(project)})
    if diff:
        audit.record(db, ctx, "project.update", "project", project.id, project_id=project.id, diff=diff)
    _touch(project)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "A project with this name already exists")
    return success_response(_serialize(db, ctx, project, detail=True))


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/members")
def add_member(
    project_id: str,
    body: MemberAdd,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    role = body.role or "member"
    if role not in MEMBER_ROLES:
        return json_response(ResponseCode.BAD_REQUEST, f"role must be one of {', '.join(MEMBER_ROLES)}")
    ref = (body.ref or "").strip()
    if body.kind == "human":
        user = _resolve_human(db, ctx, ref)
        if user is None:
            return json_response(ResponseCode.BAD_REQUEST, "Not a member of this workspace")
        existing = _find_member(db, ctx, project, "human", user.id)
        member = existing or ProjectMember(project_id=project.id, member_kind="human", user_id=user.id)
    elif body.kind == "agent":
        if not ref or not _agent_in_workspace(db, ctx, ref):
            return json_response(ResponseCode.BAD_REQUEST, "Not an agent of this workspace")
        existing = _find_member(db, ctx, project, "agent", ref)
        member = existing or ProjectMember(project_id=project.id, member_kind="agent", agent_name=ref)
    else:
        return json_response(ResponseCode.BAD_REQUEST, "kind must be human or agent")
    if existing is not None and role != "owner" and _is_last_owner(db, project, existing):
        return json_response(ResponseCode.BAD_REQUEST, "A project keeps at least one owner")
    old_role = existing.role if existing is not None else None
    member.role = role
    if existing is None:
        db.add(member)
    db.flush()
    if existing is None:
        audit.record(db, ctx, "member.add", "project_member", member.id, project_id=project.id,
                     diff=audit.created({"kind": body.kind, "ref": ref, "role": role}))
        from app.oadev import infonotes
        infonotes.member_added(db, ctx, project, member)   # N2: the person hears they were added
    elif old_role != role:
        audit.record(db, ctx, "member.update", "project_member", member.id, project_id=project.id,
                     diff={"role": [old_role, role]})
    _touch(project)
    db.commit()
    return success_response(_serialize(db, ctx, project, detail=True))


@router.delete("/projects/{project_id}/members/{kind}/{ref}")
def remove_member(
    project_id: str,
    kind: str,
    ref: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    if kind not in ("human", "agent"):
        return json_response(ResponseCode.BAD_REQUEST, "kind must be human or agent")
    member = _find_member(db, ctx, project, kind, ref)
    if member is None:
        return json_response(ResponseCode.NOT_FOUND, "Member not found")
    if _is_last_owner(db, project, member):
        return json_response(ResponseCode.BAD_REQUEST, "A project keeps at least one owner")
    if db.execute(select(ProjectAssignment.id).where(ProjectAssignment.member_id == member.id)).first():
        return json_response(ResponseCode.CONFLICT,
                             "This member still holds an assignment; remove or reassign it first")
    # U19: a role's representative stays until the role names someone else
    from app.oadev.models import OadevOrgUnit
    if db.execute(select(OadevOrgUnit.id).where(OadevOrgUnit.member_id == member.id)).first():
        return json_response(ResponseCode.CONFLICT,
                             "This member represents a role in the organisation; change the representative first")
    # Prototype 4: unfinished tasks block removal; finished ones keep their
    # assignee_label and lose the member link (FK ON DELETE SET NULL).
    if db.execute(select(ProjectTask.id).where(ProjectTask.member_id == member.id,
                                               ProjectTask.status.in_(UNFINISHED))).first():
        return json_response(ResponseCode.CONFLICT,
                             "This member still has unfinished tasks; reassign or finish them first")
    audit.record(db, ctx, "member.remove", "project_member", member.id, project_id=project.id,
                 diff=audit.removed({"kind": member.member_kind, "ref": ref, "role": member.role}))
    db.delete(member)
    _touch(project)
    db.commit()
    return success_response(_serialize(db, ctx, project, detail=True))


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/channels")
def link_channel(
    project_id: str,
    body: ChannelLink,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    ch = _channel_by_name(db, ctx, body.channel)
    # Unknown, other-workspace and invisible channels all read the same.
    if not _visible_channel(db, ctx, ch):
        return json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
    exists = db.execute(select(ProjectChannel.channel_id).where(
        ProjectChannel.project_id == project.id, ProjectChannel.channel_id == ch.id)).first()
    if not exists:
        db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
        audit.record(db, ctx, "channel.link", "channel", ch.id, project_id=project.id,
                     diff=audit.created({"channel": ch.name}))
        _touch(project)
        db.commit()
    return success_response(_serialize(db, ctx, project, detail=True))


@router.delete("/projects/{project_id}/channels/{channel_name}")
def unlink_channel(
    project_id: str,
    channel_name: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    ch = _channel_by_name(db, ctx, channel_name)
    link = None
    if _visible_channel(db, ctx, ch):
        link = db.execute(select(ProjectChannel).where(
            ProjectChannel.project_id == project.id, ProjectChannel.channel_id == ch.id)).scalar_one_or_none()
    if link is None:
        return json_response(ResponseCode.NOT_FOUND, "Channel is not linked to this project")
    audit.record(db, ctx, "channel.unlink", "channel", ch.id, project_id=project.id,
                 diff=audit.removed({"channel": ch.name,
                                     "brief_channel_id": ch.id if project.brief_channel_id == ch.id else None}))
    db.delete(link)
    if project.brief_channel_id == ch.id:
        project.brief_channel_id = None
    if project.notify_channel_id == ch.id:
        project.notify_channel_id = None
    _touch(project)
    db.commit()
    return success_response(_serialize(db, ctx, project, detail=True))


# Prototype 2: assignment routes live in their own module but on this router,
# so main.py keeps its single include_router line.
from app.oadev import assignments  # noqa: E402,F401
from app.oadev import tasks  # noqa: E402,F401  (prototype 4: tasks)
from app.oadev import reminders  # noqa: E402,F401  (prototype 3: stall reminders)
from app.oadev import docs  # noqa: E402,F401  (prototype 5: document registry)
from app.oadev import audit_routes  # noqa: E402,F401  (prototype 6: audit log)
from app.oadev import usage  # noqa: E402,F401  (prototype 6: token usage)
from app.oadev import workflows  # noqa: E402,F401  (prototype 7: workflows and approval gates)
# Prototype 8: delivery role on the shared pipeline (pipeline.add_mod; no upstream file change)
from app.oadev import routing as _oadev_routing  # noqa: E402
from app.pipeline_factory import pipeline as _oadev_pipeline  # noqa: E402
_oadev_routing.install(_oadev_pipeline)
from app.oadev import routing_routes  # noqa: E402,F401  (prototype 8: routing read API)
from app.oadev import decomposition  # noqa: E402,F401  (prototype 9: decomposition)
from app.oadev import envs  # noqa: E402,F401  (prototype 10: execution environments)
from app.oadev import templates  # noqa: E402,F401  (prototype 10: templates)
from app.oadev import skills  # noqa: E402,F401  (prototype 11: skills)
from app.oadev import principals  # noqa: E402,F401  (prototype 12: machine principals)
from app.oadev import identity as _oadev_identity  # noqa: E402  (prototype 12: verified sender, pipeline.add_mod)
_oadev_identity.install(_oadev_pipeline)
from app.oadev import changes  # noqa: E402,F401  (prototype 13: oadev.changed + GET /v1/oadev/changes)
from app.oadev import threads  # noqa: E402,F401  (prototype 13: threads)
from app.oadev import categories  # noqa: E402,F401  (prototype 13: categories and sidebar)
from app.oadev import taskview  # noqa: E402,F401  (prototype 13: one task with actions / next / blocked)
from app.oadev import inbox  # noqa: E402,F401  (U2: the person's inbox and the home summary)
from app.oadev import issues  # noqa: E402,F401  (U3: project Issues and Issue-linked tasks)
from app.oadev import metrics  # noqa: E402,F401  (U5: project metrics and the cross-project overview)
from app.oadev import search  # noqa: E402,F401  (U6: one search over documents and knowledge)
from app.oadev import closing  # noqa: E402,F401  (U9 A-1: close / reopen / retrospective)
from app.oadev import candidates  # noqa: E402,F401  (U9 B-5: member candidates with connection state)
from app.oadev import agents_dir  # noqa: E402,F401  (U13: the agent directory and each agent's machine)
from app.oadev import pins  # noqa: E402,F401  (U21: a channel's pinned posts)
from app.oadev import org  # noqa: E402,F401  (U19: the organisation chart)
from app.oadev import signals  # noqa: E402,F401  (N1: one count for every badge)
