"""The agent directory and the machine each agent runs on (OAdev fork, U13; Kie 2026-11-28 J1–J5).

    GET /v1/oadev/agents?network=

"Which agent, on which machine, in which projects" for the new UI: every agent of the workspace the viewer may
see (the upstream visibility rule, hidden_agent_names), each with its machine (workspace_members.node_id →
nodes, stamped at join), connection (presence.py: online / offline / external), model, working folder, the
projects it is in and its open tasks there. Also the machines themselves (name, host, OS, launcher version,
online by heartbeat, agent count). Read-only: pairing and removing machines stay in the devices settings (U12),
and adding agents to a machine remotely is out of scope (J3, J5). No schema change: the columns already exist.

"Machine" is the screen's word (J2); the API keeps the upstream "node".
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Node, WorkspaceMember
from app.oadev.models import Project, ProjectMember, ProjectTask
from app.oadev.presence import EXTERNAL, presence
from app.oadev.projects_router import _load_view, router
from app.response import success_response

OPEN = ("requested", "accepted", "in_progress")


def _iso(v) -> Optional[str]:
    return v.isoformat() if v else None


def node_online(node: Node, now: Optional[datetime] = None) -> bool:
    """The upstream rule (routers/nodes._format_node): a node is online while its heartbeat is fresh."""
    from app.routers.nodes import NODE_TIMEOUT
    hb = node.last_heartbeat
    if hb is None:
        return False
    if hb.tzinfo is None:
        hb = hb.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - hb) <= NODE_TIMEOUT


def machine_of(member: WorkspaceMember, nodes: dict) -> dict:
    """The machine an agent runs on, as the screens show it. An external resident agent (bit) has none."""
    if presence(member) == EXTERNAL:
        return {"node_id": None, "node_name": None, "server_host": None, "external": True}
    n = nodes.get(member.node_id) if member.node_id else None
    return {"node_id": member.node_id, "node_name": (n.name or n.hostname) if n else None,
            "server_host": member.server_host, "external": False}


def workspace_nodes(db: Session, workspace_id) -> dict:
    return {n.id: n for n in db.execute(select(Node).where(Node.workspace_id == workspace_id)).scalars()}


@router.get("/oadev/agents")
def agent_directory(network: str = Query(...), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    from app.services.access_model import hidden_agent_names, resolve_principal
    now = datetime.now(timezone.utc)
    members = [m for m in db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id)
                                     .order_by(WorkspaceMember.agent_name)).scalars()
               if m.agent_name and (m.status or "") != "removed" and not (m.agent_type or "").startswith("cloud:")]
    hidden = hidden_agent_names(db, ctx.wid, resolve_principal(db, ctx.workspace, x_workspace_token, authorization), members)
    members = [m for m in members if m.agent_name not in hidden]
    nodes = workspace_nodes(db, ctx.workspace.id)

    # projects each agent is in, with its open tasks there (one query each)
    in_projects: dict = {}
    for pm, p in db.execute(select(ProjectMember, Project).join(Project, Project.id == ProjectMember.project_id)
                            .where(Project.workspace_id == ctx.workspace.id, ProjectMember.agent_name.isnot(None))):
        in_projects.setdefault(pm.agent_name, []).append({"member_id": pm.id, "project_id": p.id, "name": p.name,
                                                          "status": p.status, "open_tasks": 0})
    open_by_member = dict(db.execute(select(ProjectTask.member_id, func.count()).where(ProjectTask.status.in_(OPEN))
                                     .group_by(ProjectTask.member_id)).all())
    agents = []
    for m in members:
        projects = in_projects.get(m.agent_name, [])
        for p in projects:
            p["open_tasks"] = int(open_by_member.get(p.pop("member_id"), 0))
        projects.sort(key=lambda p: (p["status"] != "active", p["name"].lower()))
        agents.append({
            "name": m.agent_name, "display_name": m.display_name or m.agent_name, "agent_type": m.agent_type,
            "presence": presence(m), "last_seen": _iso(m.last_heartbeat),
            "model": m.model, "working_dir": m.working_dir, "description": m.description,
            **machine_of(m, nodes),
            "projects": projects, "open_tasks": sum(p["open_tasks"] for p in projects if p["status"] == "active"),
        })
    count = {}
    for a in agents:
        if a["node_id"]:
            count[a["node_id"]] = count.get(a["node_id"], 0) + 1
    machines = [{"node_id": n.id, "name": n.name or n.hostname, "hostname": n.hostname, "os": n.os,
                 "device_type": n.device_type, "launcher_version": n.launcher_version, "online": node_online(n, now),
                 "last_seen": _iso(n.last_heartbeat), "agents": count.get(n.id, 0)}
                for n in nodes.values() if n.id in count]
    machines.sort(key=lambda x: (not x["online"], (x["name"] or "").lower()))
    return success_response({"agents": agents, "machines": machines})
