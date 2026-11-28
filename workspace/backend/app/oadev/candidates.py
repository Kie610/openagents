"""Who can be added to a project (OAdev fork, U9 B-5).

    GET /v1/projects/{pid}/member-candidates?network=

The team screen adds members by choosing, not by typing: the workspace's
people (memberships) and agents, each with whether it is already in the
project, and for agents whether it is connected now. An agent that is not
connected can still be added; the screen says so.

Personal agents (Kie 2026-11-29): someone else's personal agent is offered only when its owner lets other
members run it — the upstream "act" right on the agent (a grant to this person, a group they are in, or
everyone), the same check as starting a thread with it (can_start_agent_thread; thread sharing does not count).
Agents with no owner are not personal and stay offered. An agent already in the project is always listed (the
team screen reads its connection and machine from here).
"""

from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, WorkspaceMember, WorkspaceMembership
from app.oadev.models import ProjectMember
from app.oadev.projects_router import _load_project, router
from app.response import success_response
from app.oadev.presence import EXTERNAL, OFFLINE, presence   # upstream liveness, plus external resident agents


def _iso(v) -> Optional[str]:
    return v.isoformat() if v else None


@router.get("/projects/{project_id}/member-candidates")
def member_candidates(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
                      x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    in_project = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id)).scalars().all()
    users_in = {m.user_id for m in in_project if m.user_id}
    agents_in = {m.agent_name for m in in_project if m.agent_name}
    people = []
    for ms, u in db.execute(select(WorkspaceMembership, User).join(User, User.id == WorkspaceMembership.user_id)
                            .where(WorkspaceMembership.workspace_id == ctx.workspace.id)).all():
        people.append({"kind": "human", "ref": u.email, "display_name": u.display_name or u.email, "role": ms.role,
                       "in_project": u.id in users_in})
    agents = []
    from app.oadev.agents_dir import machine_of, workspace_nodes
    nodes = workspace_nodes(db, ctx.workspace.id)   # U13: the machine each agent runs on
    from app.services.access_model import can_start_agent_thread, resolve_principal
    principal = resolve_principal(db, ctx.workspace, x_workspace_token, authorization)
    for a in db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id)).scalars():
        if not a.agent_name or (a.status or "") == "removed":
            continue
        if a.agent_name not in agents_in and (a.owner_email or "").strip()                 and not can_start_agent_thread(db, ctx.wid, principal, a):
            continue   # a personal agent its owner has not let others run
        state = presence(a)   # online / offline / external (resident outside, no heartbeat: bit)
        agents.append({"kind": "agent", "ref": a.agent_name, "display_name": a.display_name or a.agent_name,
                       "connected": state != OFFLINE, "presence": state, "last_seen": _iso(a.last_heartbeat),
                       "agent_type": a.agent_type, "in_project": a.agent_name in agents_in, **machine_of(a, nodes)})
    people.sort(key=lambda x: (x["in_project"], (x["display_name"] or "").lower()))
    agents.sort(key=lambda x: (x["in_project"], not x["connected"], x["ref"].lower()))
    return success_response({"people": people, "agents": agents})


@router.get("/oadev/agent-presence")
def agent_presence(network: str = Query(...), db: Session = Depends(get_db),
                   x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """U10 H1: the workspace's agents as busy / idle / offline for the home's state orbs. Busy = connected and
    holding a task in progress in an open project; idle = connected; offline = no fresh heartbeat (upstream rule);
    external = resident outside with no heartbeat (presence.py), busy too when it holds a task in progress."""
    from app.oadev.models import Project, ProjectTask
    from app.oadev.projects_router import _load_view
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    busy = {name for (name,) in db.execute(
        select(ProjectMember.agent_name).join(ProjectTask, ProjectTask.member_id == ProjectMember.id)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(Project.workspace_id == ctx.workspace.id, Project.status == "active",
               ProjectTask.status == "in_progress", ProjectMember.agent_name.isnot(None)))}
    out = []
    from app.oadev.agents_dir import machine_of, workspace_nodes
    nodes = workspace_nodes(db, ctx.workspace.id)   # U13: the machine each agent runs on
    for a in db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id)
                        .order_by(WorkspaceMember.agent_name)).scalars():
        if not a.agent_name or (a.status or "") == "removed" or (a.agent_type or "") == "cloud:openagents":
            continue
        p = presence(a)
        state = "offline" if p == OFFLINE else "busy" if a.agent_name in busy else "external" if p == EXTERNAL else "idle"
        out.append({"name": a.agent_name, "display_name": a.display_name or a.agent_name, "state": state,
                    "node_name": machine_of(a, nodes)["node_name"]})
    return success_response({"agents": out})
