"""Shared state machine for assignments and tasks (OAdev fork, prototype 4).

Both ProjectAssignment and ProjectTask carry WorkItemStateMixin's columns;
everything that drives those columns lives here so the two can never
disagree: the transition table, the conditional UPDATE, who counts as the
assignee, who may do owner actions, the per-row `actions`, the common
serialization and the agent curl lines.

Transitions (anything else is 409; each is a conditional UPDATE on the
expected source status, so a double click is 409 too; every transition also
resets the reminder state):

    accept     assignee  requested            -> accepted
    decline    assignee  requested|accepted   -> declined
    start      assignee  accepted             -> in_progress
    complete   assignee  in_progress          -> done
    rerequest  manage    declined             -> requested
    reopen     manage    done                 -> in_progress
    reassign   manage    any but done         -> requested (previous record cleared)
"""

import os
from datetime import datetime
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.oadev import audit
from app.models import User
from app.oadev.models import Project, ProjectMember, _now
from app.oadev.projects_router import _is_project_owner, _is_uuid
from app.oadev.stall import is_stalled
from app.response import ResponseCode, json_response
from app.routers.sharing import _Ctx

MAX_NOTE = 2000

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
REASSIGN_SOURCES = ("requested", "accepted", "declined", "in_progress")

PHASE_LABEL_JA = {"research": "調査", "hearing": "ヒアリング", "design": "設計", "implementation": "実装", "test": "テスト"}

IDENTIFY_HINT = (
    "Assignee actions need to know which agent is calling. "
    "Send the header 'X-Agent-Name: <your agent name>' together with X-Workspace-Token."
)
MANAGE_HINT = "Only a signed-in project owner or workspace admin (or the proxy agent) can do this"


# ---------------------------------------------------------------------------
# Who is calling
# ---------------------------------------------------------------------------

def proxy_agents() -> set:
    """Agents allowed to act for people (owner actions, creating tasks for others): bit."""
    return {n.strip() for n in os.environ.get("OADEV_PROXY_AGENTS", "bit").split(",") if n.strip()}


def is_person(ctx: _Ctx) -> bool:
    v = ctx.viewer
    return v.kind == "human" and bool(v.email) and not v.is_agent and not v.machine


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
    if not is_person(ctx):
        return False
    return role_at_least(ctx.role, "admin") or _is_project_owner(db, ctx, project)


def caller_is(db: Session, ctx: _Ctx, member: Optional[ProjectMember]) -> bool:
    """Is the caller this member? Agents only via an agent principal."""
    if member is None:
        return False
    if member.member_kind == "agent":
        return ctx.viewer.is_agent and ctx.viewer.agent_name == member.agent_name
    if not is_person(ctx):
        return False
    uid = db.execute(select(User.id).where(User.email == ctx.viewer.email)).scalar_one_or_none()
    return uid is not None and uid == member.user_id


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def clean_note(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v[:MAX_NOTE] or None


def member_in_project(db: Session, project: Project, member_id: Optional[str]) -> Optional[ProjectMember]:
    """The member, only if it belongs to *this* project."""
    if not _is_uuid(member_id):
        return None
    return db.execute(
        select(ProjectMember).where(ProjectMember.id == member_id, ProjectMember.project_id == project.id)
    ).scalar_one_or_none()


def member_label(member: Optional[ProjectMember], email: Optional[str]) -> str:
    if member is None:
        return ""
    return member.agent_name if member.member_kind == "agent" else (email or "")


def phase_label(phase: Optional[str]) -> str:
    return f"{PHASE_LABEL_JA.get(phase, phase)}（{phase}）" if phase else ""


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------

def transition(db: Session, item, sources: tuple, target: str, values: dict) -> bool:
    """Conditional UPDATE: only from an expected source status. False = lost the race / wrong state."""
    model = type(item)
    now = _now()
    result = db.execute(
        update(model)
        .where(model.id == item.id, model.status.in_(sources))
        .values(status=target, last_transition_at=now, updated_at=now,
                # any transition restarts the stall clock (prototype 3)
                last_reminded_at=None, remind_count=0, escalated_at=None, **values)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def reassign_values(ctx: _Ctx, member_id: str) -> dict:
    return {"member_id": member_id, "requested_at": _now(), "requested_by": ctx.viewer.label,
            "responded_at": None, "responded_by": None, "started_at": None, "completed_at": None,
            "decline_reason": None}


def act(db: Session, ctx: _Ctx, project: Project, item, member: Optional[ProjectMember],
        action: str, reason: Optional[str]):
    """Check the caller, then run one transition. Returns an error response, or None on success
    (the caller commits, refreshes and notifies)."""
    now = _now()
    closing_out = False
    if action == "complete" and item.KIND == "task" and not caller_is(db, ctx, member):
        from app.oadev.decomposition import requester_may_complete  # U9 B-8
        closing_out = requester_may_complete(db, ctx, item)
    if action == "start" and item.KIND == "task":
        from app.oadev.decomposition import waiting_on  # U9 B-6
        held = waiting_on(db, item.id)
        if held:
            return json_response(ResponseCode.CONFLICT, f"Waiting for the predecessor items to settle ({', '.join(held)})")
    if action in ASSIGNEE_ACTIONS:
        if not closing_out and not caller_is(db, ctx, member):
            if ctx.viewer.machine:
                return json_response(ResponseCode.FORBIDDEN, IDENTIFY_HINT)
            return json_response(ResponseCode.FORBIDDEN, "Only the assignee can do this")
        sources, target = ASSIGNEE_ACTIONS[action]
        values = {}
        if action in ("accept", "decline"):
            values = {"responded_at": now, "responded_by": ctx.viewer.label}
        if action == "decline":
            values["decline_reason"] = clean_note(reason)
        if action == "start":
            values = {"started_at": now}
        if action == "complete":
            values = {"completed_at": now}
    elif action in OWNER_ACTIONS:
        if not can_manage(db, ctx, project):
            return json_response(ResponseCode.FORBIDDEN, MANAGE_HINT)
        if action == "rerequest" and member is None:
            return json_response(ResponseCode.CONFLICT, "No assignee; reassign it first")
        sources, target = OWNER_ACTIONS[action]
        if action == "rerequest":
            values = {"requested_at": now, "requested_by": ctx.viewer.label, "responded_at": None,
                      "responded_by": None, "decline_reason": None, "started_at": None, "completed_at": None}
        else:  # reopen
            values = {"completed_at": None}
    else:
        return json_response(ResponseCode.NOT_FOUND, "Unknown action")
    if action == "complete" and item.KIND == "task":
        from app.oadev.decomposition import blockers  # prototype 9: Q3
        why = blockers(db, item)
        if why:
            return json_response(ResponseCode.CONFLICT, why)
    if not transition(db, item, sources, target, values):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"Cannot {action} a {item.KIND} that is {item.status}")
    if item.KIND == "task" and target in ("done", "declined"):
        from app.oadev.envs import auto_release_for_task  # prototype 10, Q3
        auto_release_for_task(db, item.id, f"task {target}")
    if item.KIND == "task":
        from app.oadev.taskchannels import set_archived  # prototype 13 §3: the task's own channel follows it
        set_archived(db, item.id, target in ("done", "declined"))
    # prototype 6: same transaction as the transition (the caller commits)
    # U23: the decline reason, and the completion report a person writes (kept in the audit trail)
    audit.record(db, ctx, f"{item.KIND}.{action}", item.KIND, item.id, project_id=project.id,
                 diff={"status": [item.status, target]},
                 reason=clean_note(reason) if action in ("decline", "complete") else None)
    return None


# U23 (Kie 2026-11-29, case A): an owner / admin takes a task over — it becomes theirs and accepted, in one step.
# The accept / start / complete transitions stay the assignee's own, so who did the work never blurs (the
# verification-by-another and U8 rules keep holding).
TAKE_SOURCES = ("requested", "accepted", "declined")


def own_member(db: Session, ctx: _Ctx, project: Project) -> Optional[ProjectMember]:
    """The caller's own membership of the project (a signed-in person), if any."""
    if not is_person(ctx):
        return None
    uid = db.execute(select(User.id).where(User.email == ctx.viewer.email)).scalar_one_or_none()
    if uid is None:
        return None
    return db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                  ProjectMember.user_id == uid)).scalar_one_or_none()


def may_take(db: Session, ctx: _Ctx, project: Project, item, member: Optional[ProjectMember]) -> bool:
    return (item.status in TAKE_SOURCES and can_manage(db, ctx, project) and is_person(ctx)
            and not caller_is(db, ctx, member) and own_member(db, ctx, project) is not None)


def actions(db: Session, ctx: _Ctx, item, member: Optional[ProjectMember],
            can_edit: bool, manage: bool) -> list:
    out = []
    if caller_is(db, ctx, member):
        out += [name for name, (src, _) in ASSIGNEE_ACTIONS.items() if item.status in src]
    if manage:
        out += [name for name, (src, _) in OWNER_ACTIONS.items()
                if item.status in src and not (name == "rerequest" and member is None)]
        if item.status != "done":
            out.append("reassign")
    if can_edit:
        out.append("edit_note")
    if manage:
        out.append("delete")
    return out


def state_fields(item, now) -> dict:
    return {
        "status": item.status,
        "note": item.note,
        "decline_reason": item.decline_reason,
        "requested_at": iso(item.requested_at),
        "requested_by": item.requested_by,
        "responded_at": iso(item.responded_at),
        "responded_by": item.responded_by,
        "started_at": iso(item.started_at),
        "completed_at": iso(item.completed_at),
        "last_transition_at": iso(item.last_transition_at),
        "updated_at": iso(item.updated_at),
        "stalled": item.member_id is not None and is_stalled(item, now),
        "remind_count": item.remind_count or 0,
        "last_reminded_at": iso(item.last_reminded_at),
        "escalated_at": iso(item.escalated_at),
    }


def assignee_fields(member: Optional[ProjectMember], email, display_name, agent, fallback_label=None) -> Optional[dict]:
    if member is None:
        return None if not fallback_label else {
            "member_id": None, "kind": None, "ref": fallback_label, "display_name": None,
            "agent_type": None, "model": None, "removed": True,
        }
    return {
        "member_id": member.id,
        "kind": member.member_kind,
        "ref": member_label(member, email),
        "display_name": display_name,
        "agent_type": agent.agent_type if agent else None,
        # Model of record is WorkspaceMember.model (null = the CLI's own default).
        "model": agent.model if agent else None,
        "removed": bool(agent and agent.status == "removed"),
    }


# ---------------------------------------------------------------------------
# Agent instructions (decision: curl examples ride along with every notice)
# ---------------------------------------------------------------------------

def item_path(project: Project, item) -> str:
    return f"/v1/projects/{project.id}/{item.KIND}s/{item.id}"


def agent_ops_lines(project: Project, item, agent_name: str) -> list:
    base = item_path(project, item)
    hdr = f"-H \"X-Workspace-Token: $TOKEN\" -H \"X-Agent-Name: {agent_name}\" -H \"Content-Type: application/json\""
    body = f"-d '{{\"network\":\"{project.workspace_id}\"}}'"
    lines = [
        "操作例（X-Agent-Name が必須）:",
        f"- 受諾: curl -X POST {hdr} {body} $API{base}/accept",
        f"- 辞退: curl -X POST {hdr} -d '{{\"network\":\"{project.workspace_id}\",\"reason\":\"理由\"}}' $API{base}/decline",
        f"- 着手: curl -X POST {hdr} {body} $API{base}/start",
        f"- 完了: curl -X POST {hdr} {body} $API{base}/complete",
    ]
    if item.KIND == "task":   # U9 B-10: where the result goes
        lines.insert(4, f"- 成果物の登録（資料を作ってから）: curl -X POST {hdr} -d '{{\"network\":\"{project.workspace_id}\","
                        f"\"from_kind\":\"task\",\"from_id\":\"{item.id}\",\"to_doc\":\"<資料の id>\",\"relation\":\"deliverable\"}}'"
                        f" $API/v1/oadev/doc-references")
    return lines


def describe(project: Project, item) -> str:
    """One-line name of the item for messages."""
    if item.KIND == "task":
        extra = f"・工程「{phase_label(item.phase)}」" if item.phase else ""
        return f"プロジェクト「{project.name}」のタスク「{item.title}」{extra}"
    return f"プロジェクト「{project.name}」の工程「{phase_label(item.phase)}」"


TASK_FLOW = ("期待する流れ: ① 受諾（または辞退）→ ② 着手 → ③ 成果物を資料にして登録（relation: deliverable）→ ④ 完了報告。受諾だけで止めず、完了報告まで進めてください。"
             # Kie 2026-12-01 (design case B): agents read the work's state from work_state, not from status
             "\nタスクが終わったかどうかは work_state で見てください。status が done でも、work_state が awaiting_approval（承認待ち）・"
             "awaiting_verification（検証待ち）なら仕事はまだ終わっていません。returned（差し戻し）なら、次の回のタスクが別に作られます。")


def compose(project: Project, item, member: ProjectMember, lead: str) -> str:
    """Notice body (without the @mention; delivery adds it). U9 B-10: a task notice states the expected flow;
    the operation examples follow under 「操作例」 (the UI folds them)."""
    lines = [f"{describe(project, item)}: {lead}"]
    # N2 (usability test 2): the expected flow and the operation examples are for agents; a person reads only
    # what was asked (and presses the buttons on the screen)
    if item.KIND == "task" and member.member_kind == "agent":
        lines.append(TASK_FLOW)
    if item.note:
        lines.append(f"補足: {item.note}")
    if member.member_kind == "agent":
        lines += agent_ops_lines(project, item, member.agent_name)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Reminder claim (prototype 3), generic over the two kinds
# ---------------------------------------------------------------------------

def claim(db: Session, item, values: dict, *, audit_as: Optional[dict] = None) -> bool:
    """Take a reminder step only if nothing changed since the row was read.

    audit_as = {"workspace_id", "project_id", "action", "request_id"}: when
    given, the step is audited (actor system:reminders) in the same commit."""
    model = type(item)
    cond = [
        model.id == item.id,
        model.status == item.status,
        model.remind_count == (item.remind_count or 0),
        model.escalated_at.is_(None),
        model.last_reminded_at.is_(None) if item.last_reminded_at is None
        else model.last_reminded_at == item.last_reminded_at,
    ]
    result = db.execute(update(model).where(*cond).values(**values).execution_options(synchronize_session=False))
    won = result.rowcount == 1
    if won and audit_as:
        diff = {k: [audit.clip(getattr(item, k, None)), audit.clip(v)] for k, v in values.items()}
        audit.record(db, None, audit_as["action"], item.KIND, item.id, project_id=audit_as["project_id"],
                     workspace_id=audit_as["workspace_id"], actor=audit.SYSTEM_REMINDERS, diff=diff,
                     request_id=audit_as.get("request_id"))
    db.commit()
    return won
