"""Who can be added to a project (OAdev fork, U9 B-5).

    GET /v1/projects/{pid}/member-candidates?network=

The team screen adds members by choosing, not by typing: the workspace's
people (memberships) and agents, each with whether it is already in the
project, and for agents whether it is connected now. An agent that is not
connected can still be added; the screen says so.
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
from app.mods.workspace_mod import _member_is_online   # upstream liveness: online and a fresh heartbeat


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
    for a in db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id)).scalars():
        if not a.agent_name or (a.status or "") == "removed":
            continue
        agents.append({"kind": "agent", "ref": a.agent_name, "display_name": a.display_name or a.agent_name,
                       "connected": _member_is_online(a), "last_seen": _iso(a.last_heartbeat),
                       "agent_type": a.agent_type, "in_project": a.agent_name in agents_in})
    people.sort(key=lambda x: (x["in_project"], (x["display_name"] or "").lower()))
    agents.sort(key=lambda x: (x["in_project"], not x["connected"], x["ref"].lower()))
    return success_response({"people": people, "agents": agents})
