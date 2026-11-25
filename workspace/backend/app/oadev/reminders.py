"""Stall reminders (OAdev fork, prototypes 3-4).

    POST /v1/oadev/reminders/run {network}

Called every 5 minutes by an external runner (WSL systemd timer, decision
Q4) with the workspace token. For each assignment and task of the workspace
that has sat in requested / accepted / in_progress past its threshold
(app.oadev.stall):

- remind the assignee, at most every interval, up to the maximum count;
- after the last reminder's interval, escalate once to the project owners
  and stop.

Each step is still claimed per item with a conditional UPDATE on the state
the runner read, so two runs at once (or a run racing a transition) never
send twice. What was claimed is then **sent in batches** (prototype 4,
decision 4): one message per assignee and destination channel listing every
stalled item, and one escalation per project to its owners — so an agent
with five stalled tasks is woken once, not five times. Any transition
resets the state (workitems.transition), which also stops the reminders.
Unassigned tasks are never reminded. Registered on the projects router;
main.py is unchanged.
"""

import logging
import uuid
from collections import OrderedDict
from typing import Optional

from fastapi import Depends, Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import User
from app.oadev import workitems as wi
from app.oadev.delivery import deliver, resolve_channel
from app.oadev.models import Project, ProjectAssignment, ProjectMember, ProjectTask, _now
from app.oadev.projects_router import router
from app.oadev.stall import max_reminders, next_step, stall_hours
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _load

logger = logging.getLogger(__name__)

WATCHED = ("requested", "accepted", "in_progress")
STATUS_JA = {"requested": "依頼中（未応答）", "accepted": "受諾済み・未着手", "in_progress": "作業中"}

# Kept for older imports (tests).
_claim = wi.claim


class RunBody(BaseModel):
    network: str


def _owners(db: Session, project: Project) -> list:
    return db.execute(
        select(ProjectMember).where(ProjectMember.project_id == project.id, ProjectMember.role == "owner")
    ).scalars().all()


def _assignee_label(db: Session, member: ProjectMember) -> str:
    if member.member_kind == "agent":
        return member.agent_name
    return db.execute(select(User.email).where(User.id == member.user_id)).scalar_one_or_none() or "?"


def _candidates(db: Session, workspace) -> list:
    """(item, project, member) for every watched, assigned, not-yet-escalated item."""
    out = []
    for model in (ProjectAssignment, ProjectTask):
        out += db.execute(
            select(model, Project, ProjectMember)
            .join(Project, Project.id == model.project_id)
            .join(ProjectMember, ProjectMember.id == model.member_id)  # unassigned tasks drop out here
            .where(Project.workspace_id == workspace.id, Project.status == "active",
                   model.status.in_(WATCHED), model.escalated_at.is_(None))
        ).all()
    return out


def _identity(member: ProjectMember) -> tuple:
    return ("agent", member.agent_name) if member.member_kind == "agent" else ("human", member.user_id)


def _item_id_key(item) -> str:
    return "assignment_id" if item.KIND == "assignment" else "task_id"


def _state(item, hours) -> str:
    return f"{STATUS_JA.get(item.status, item.status)}のまま {hours[item.status]:g} 時間以上"


def _remind_text(db: Session, entries: list, hours) -> str:
    """entries: [(item, project, member, n)] for one assignee and one channel."""
    if len(entries) == 1:
        item, project, member, n = entries[0]
        lead = (f"停滞しています（{_state(item, hours)}）。催促 {n}/{max_reminders()} 回目です。"
                f"状態を進めるか、辞退してください。")
        return wi.compose(project, item, member, lead)
    member = entries[0][2]
    lines = [f"停滞している仕事が {len(entries)} 件あります。それぞれ状態を進めるか、辞退してください。"]
    for item, project, _m, n in entries:
        lines.append(f"- {wi.describe(project, item)}: {_state(item, hours)}（催促 {n}/{max_reminders()} 回目）")
        if member.member_kind == "agent":
            lines.append(f"  操作のパス: $API{wi.item_path(project, item)}/{{accept|decline|start|complete}}")
    if member.member_kind == "agent":
        lines.append(f"共通のヘッダー: -H \"X-Workspace-Token: $TOKEN\" -H \"X-Agent-Name: {member.agent_name}\" "
                     f"-H \"Content-Type: application/json\"、本文: {{\"network\":\"{entries[0][1].workspace_id}\"}}"
                     f"（辞退は \"reason\" も付けられます）")
    return "\n".join(lines)


def _escalation_text(db: Session, entries: list) -> str:
    """entries: [(item, project, member, count)] for one project."""
    if len(entries) == 1:
        item, project, member, count = entries[0]
        return (f"{wi.describe(project, item)}: 担当 {_assignee_label(db, member)} が "
                f"{count} 回の催促後も{STATUS_JA.get(item.status, item.status)}のままです。"
                f"担当の差し替えか再依頼を検討してください。以後の自動催促は止めます。")
    project = entries[0][1]
    lines = [f"プロジェクト「{project.name}」で、{len(entries)} 件の仕事が催促の上限を過ぎても止まったままです。"
             f"担当の差し替えか再依頼を検討してください。以後の自動催促は止めます。"]
    for item, _p, member, count in entries:
        lines.append(f"- {wi.describe(project, item)}: 担当 {_assignee_label(db, member)}、"
                     f"{STATUS_JA.get(item.status, item.status)}のまま（催促 {count} 回）")
    return "\n".join(lines)


def run_for_workspace(db: Session, workspace, now=None) -> list:
    now = now or _now()
    hours = stall_hours()
    report = []
    reminders = OrderedDict()    # (assignee identity, channel id) -> [(item, project, member, n)]
    escalations = OrderedDict()  # project id -> [(item, project, member, count)]
    run_id = str(uuid.uuid4())   # prototype 6: groups the audit rows of one pass

    # 1) claim each step one item at a time (double-send protection stays per item)
    from app.oadev.decomposition import frozen  # prototype 9
    for item, project, member in _candidates(db, workspace):
        if item.KIND == "task" and frozen(db, item.id):
            continue  # the parent waits on its sub-tasks
        step = next_step(item, now)
        if step is None:
            continue
        count = item.remind_count or 0
        if step == "remind":
            if not wi.claim(db, item, {"remind_count": count + 1, "last_reminded_at": now},
                            audit_as={"workspace_id": workspace.id, "project_id": project.id,
                                      "action": "reminder.sent", "request_id": run_id}):
                continue
            ch = resolve_channel(db, project, getattr(item, "channel_id", None))
            key = (_identity(member), ch.id if ch is not None else None)
            reminders.setdefault(key, []).append((item, project, member, count + 1))
            report.append({"kind": item.KIND, _item_id_key(item): item.id, "step": "remind", "count": count + 1})
        else:
            if not wi.claim(db, item, {"escalated_at": now},
                            audit_as={"workspace_id": workspace.id, "project_id": project.id,
                                      "action": "escalation", "request_id": run_id}):
                continue
            escalations.setdefault(project.id, []).append((item, project, member, count))
            report.append({"kind": item.KIND, _item_id_key(item): item.id, "step": "escalate"})

    # 2) send in batches: one message per assignee and channel, one escalation per project
    for (_who, channel_id), entries in reminders.items():
        item, project, member, n = entries[0]
        meta = {"kind": "reminder", "project_id": project.id,
                "items": [{"kind": e[0].KIND, "id": e[0].id, "count": e[3]} for e in entries]}
        if len(entries) == 1:
            meta.update({"count": n, _item_id_key(item): item.id})
        title = (f"{project.name}: 催促 {n}/{max_reminders()}" if len(entries) == 1
                 else f"停滞中の仕事 {len(entries)} 件の催促")
        done = deliver(db, workspace, project, [member], _remind_text(db, entries, hours),
                       title=title, meta=meta, channel_id=channel_id)
        for row in report:
            if row["step"] == "remind" and any(row.get(_item_id_key(e[0])) == e[0].id for e in entries):
                row["delivered"] = done
    for _pid, entries in escalations.items():
        project = entries[0][1]
        meta = {"kind": "escalation", "project_id": project.id,
                "items": [{"kind": e[0].KIND, "id": e[0].id} for e in entries]}
        if len(entries) == 1:
            meta[_item_id_key(entries[0][0])] = entries[0][0].id
        done = deliver(db, workspace, project, _owners(db, project), _escalation_text(db, entries),
                       title=f"{project.name}: 停滞のエスカレーション", meta=meta)
        for row in report:
            if row["step"] == "escalate" and any(row.get(_item_id_key(e[0])) == e[0].id for e in entries):
                row["delivered"] = done
    # prototype 7: sync workflow runs (approvals decided upstream) and remind approvers
    from app.oadev import workflows
    report += workflows.sync_workspace(db, workspace, now)
    from app.oadev import decomposition
    report += decomposition.sync_workspace(db, workspace, now)
    from app.oadev import envs
    report += envs.sync_workspace(db, workspace, now)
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
