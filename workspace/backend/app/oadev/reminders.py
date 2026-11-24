"""Stall reminders (OAdev fork, prototype 3).

    POST /v1/oadev/reminders/run {network}

Called every 5 minutes by an external runner (WSL systemd timer, decision
Q4) with the workspace token. For each assignment of the workspace that has
sat in requested / accepted / in_progress past its threshold (app.oadev.stall):

- remind the assignee, at most every interval, up to the maximum count;
- after the last reminder's interval, escalate once to the project owners
  and stop.

Each step is claimed with a conditional UPDATE on the state the runner read,
so two runs at once (or a run racing a transition) never send twice. Any
transition resets the state (assignments._transition), which also stops the
reminders. Registered on the projects router; main.py is unchanged.
"""

import logging
from typing import Optional

from fastapi import Depends, Header
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import User
from app.oadev.assignments import _PHASE_LABEL_JA, compose
from app.oadev.delivery import deliver
from app.oadev.models import Project, ProjectAssignment, ProjectMember, _now
from app.oadev.projects_router import router
from app.oadev.stall import max_reminders, next_step, stall_hours
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _load

logger = logging.getLogger(__name__)

WATCHED = ("requested", "accepted", "in_progress")
STATUS_JA = {"requested": "依頼中（未応答）", "accepted": "受諾済み・未着手", "in_progress": "作業中"}


class RunBody(BaseModel):
    network: str


def _claim(db: Session, a: ProjectAssignment, values: dict) -> bool:
    """Take this step only if nothing changed since we read the row."""
    cond = [
        ProjectAssignment.id == a.id,
        ProjectAssignment.status == a.status,
        ProjectAssignment.remind_count == (a.remind_count or 0),
        ProjectAssignment.escalated_at.is_(None),
    ]
    cond.append(ProjectAssignment.last_reminded_at.is_(None) if a.last_reminded_at is None
                else ProjectAssignment.last_reminded_at == a.last_reminded_at)
    result = db.execute(update(ProjectAssignment).where(*cond).values(**values)
                        .execution_options(synchronize_session=False))
    db.commit()
    return result.rowcount == 1


def _owners(db: Session, project: Project) -> list:
    return db.execute(
        select(ProjectMember).where(ProjectMember.project_id == project.id, ProjectMember.role == "owner")
    ).scalars().all()


def _assignee_label(db: Session, member: ProjectMember) -> str:
    if member.member_kind == "agent":
        return member.agent_name
    return db.execute(select(User.email).where(User.id == member.user_id)).scalar_one_or_none() or "?"


def run_for_workspace(db: Session, workspace, now=None) -> list:
    now = now or _now()
    rows = db.execute(
        select(ProjectAssignment, Project, ProjectMember)
        .join(Project, Project.id == ProjectAssignment.project_id)
        .join(ProjectMember, ProjectMember.id == ProjectAssignment.member_id)
        .where(Project.workspace_id == workspace.id, Project.status == "active",
               ProjectAssignment.status.in_(WATCHED), ProjectAssignment.escalated_at.is_(None))
    ).all()
    report = []
    hours = stall_hours()
    for a, project, member in rows:
        step = next_step(a, now)
        if step is None:
            continue
        count = (a.remind_count or 0)
        state = f"{STATUS_JA.get(a.status, a.status)}のまま {hours[a.status]:g} 時間以上"
        if step == "remind":
            if not _claim(db, a, {"remind_count": count + 1, "last_reminded_at": now}):
                continue
            n = count + 1
            lead = f"停滞しています（{state}）。催促 {n}/{max_reminders()} 回目です。状態を進めるか、辞退してください。"
            done = deliver(db, workspace, project, [member], compose(project, a, member, lead),
                           title=f"{project.name}: 催促 {n}/{max_reminders()}",
                           meta={"kind": "reminder", "count": n, "assignment_id": a.id, "project_id": project.id})
            report.append({"assignment_id": a.id, "step": "remind", "count": n, "delivered": done})
        else:  # escalate
            if not _claim(db, a, {"escalated_at": now}):
                continue
            phase = f"{_PHASE_LABEL_JA.get(a.phase, a.phase)}（{a.phase}）"
            text = (f"プロジェクト「{project.name}」の工程「{phase}」: 担当 {_assignee_label(db, member)} が "
                    f"{count} 回の催促後も{STATUS_JA.get(a.status, a.status)}のままです。"
                    f"担当の差し替えか再依頼を検討してください。以後の自動催促は止めます。")
            done = deliver(db, workspace, project, _owners(db, project), text,
                           title=f"{project.name}: 停滞のエスカレーション",
                           meta={"kind": "escalation", "assignment_id": a.id, "project_id": project.id})
            report.append({"assignment_id": a.id, "step": "escalate", "delivered": done})
    return report


@router.post("/oadev/reminders/run")
def run_reminders(
    body: RunBody,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not (ctx.viewer.machine or ctx.viewer.is_agent or role_at_least(ctx.role, "admin")):
        return json_response(ResponseCode.FORBIDDEN, "The reminder runner needs the workspace token or an admin")
    report = run_for_workspace(db, ctx.workspace)
    return success_response({"ran_at": _now().isoformat(), "actions": report})
