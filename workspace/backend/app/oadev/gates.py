"""Approval gates for workflow steps (OAdev fork, prototype 7).

The record is upstream's `approvals` row (ApprovalRequest) — there is no
fork approval table. A gate is opened here rather than through
services.approvals.create_request because upstream auto-approves when no
saved policy matches (policy_for → "allow"); a step that requires approval
must stop anyway. So:

    required = max(policy evaluation, step approval_floor)   # allow never wins
    policy "block" → the gate is rejected at once

The row, the in-thread approval card (message_type "approval") and the
inbox notices follow upstream's shapes, so people decide in upstream's UI /
POST /v1/approvals/{id}/approve, which only signed-in people can do
(decision Q1: no agent, bit included, resolves). Upstream's resolve then
@mentions requested_by (the step's agent) in the thread.

Known coupling: this mirrors the posting part of
services.approvals.create_request (uses its serialize / _request_text /
_emit helpers); a change there needs a look here.
"""

from typing import Optional

from sqlalchemy import select

from app.models import ApprovalRequest, Channel, User, WorkspaceMembership
from app.oadev.models import Project, ProjectMember, _now
from app.services import approvals as svc

KIND = "other"           # upstream accepts only its fixed kinds
FLOORS = ("any", "admin", "owner")
_RANK = {"allow": 0, "any": 1, "admin": 2, "owner": 3}
WORKFLOW_AGENT = "oadev-workflow"  # requested_by when the step's assignee is a person


def required_role(policy: str, floor: str) -> str:
    """The stronger of the policy and the step floor. "allow" (and member-style
    rules, which carry their own reviewers) count as "any": never weaker."""
    p = policy if policy in FLOORS else "any"
    f = floor if floor in FLOORS else "any"
    return max(p, f, key=lambda r: _RANK[r])


def _approvers(db, ws_id: str, project: Project, a: ApprovalRequest) -> set:
    """Who gets the inbox notice: named reviewers / assignee, else the
    project's human owners and workspace members able to resolve."""
    req = a.policy_requirements or {}
    if req.get("members"):
        return set(req["members"])
    if a.assignee_email:
        return {a.assignee_email}
    owners = db.execute(
        select(User.email).join(ProjectMember, ProjectMember.user_id == User.id)
        .where(ProjectMember.project_id == project.id, ProjectMember.role == "owner")
    ).scalars().all()
    rows = db.execute(select(User.email, WorkspaceMembership.role).join(
        WorkspaceMembership, WorkspaceMembership.user_id == User.id).where(
        WorkspaceMembership.workspace_id == ws_id)).all()
    able = {e for e, role in rows if svc.role_can_resolve(role, a.required_role)}
    return {e for e in owners if e in able} or able


def open_gate(db, workspace, project: Project, channel: Optional[Channel], *, run_name: str, step: dict,
              run_id: str, requested_by: Optional[str]) -> ApprovalRequest:
    """Create the approval for a finished step (no commit). Returns the row;
    its status is pending, or rejected when a policy blocks the action."""
    ws_id = str(workspace.id)
    channel_name = channel.name if channel is not None else "general"
    action = f"ワークフロー「{run_name}」: ステップ「{step.get('title') or step['key']}」の承認"
    details = f"run {run_id} / step {step['key']}" + (f"\n{step['note']}" if step.get("note") else "")
    requirements = {}
    rules = svc.effective_rules(db, ws_id, channel_name)
    policy, policy_note = svc.evaluate_policy(rules, KIND, action, details, requirements=requirements)
    agent = requested_by or WORKFLOW_AGENT
    a = ApprovalRequest(
        workspace_id=ws_id, channel_name=channel_name, requested_by=agent, kind=KIND, action=action,
        details=details, risk=None, required_role=required_role(policy, step.get("approval_floor") or "any"),
        assignee_email=(requirements["members"][0] if len(requirements.get("members") or []) == 1 else None),
        policy_requirements=requirements or None, status=svc.STATUS_PENDING, note=policy_note,
    )
    if policy == svc.POLICY_BLOCK:
        a.status = svc.STATUS_REJECTED
        a.resolved_by = "policy"
        a.resolved_at = _now()
        a.note = "Blocked by workspace policy." + (" " + policy_note if policy_note else "")
    db.add(a)
    db.flush()

    if channel is not None:
        from openagents.core.onm_events import Event
        owner = svc.agent_owner_email(db, ws_id, agent)
        event = Event(
            type="workspace.message.posted", source=f"openagents:{agent}", target=f"channel/{channel_name}",
            payload={"content": svc._request_text(a), "message_type": "approval",
                     "approval": svc.serialize(a, owner_email=owner)},
            metadata={"approval_id": a.id, "oadev": {"kind": "workflow_gate", "run_id": run_id,
                                                       "step_key": step["key"]}},
        )
        a.request_event_id = event.id
        svc._emit(db, workspace, event)
    if a.status == svc.STATUS_PENDING:
        notify_approvers(db, workspace, project, a, title=f"{project.name}: 承認待ち", lead=action)
    db.flush()
    return a


def notify_approvers(db, workspace, project: Project, a: ApprovalRequest, *, title: str, lead: str) -> int:
    from app.services.notify import REASON_APPROVAL, notify
    ws_id = str(workspace.id)
    sent = 0
    for email in sorted(_approvers(db, ws_id, project, a)):
        notify(db, ws_id, source=f"openagents:{a.requested_by}", title=title,
               message=f"{lead}\n{a.details or ''}".strip(), priority="high", channel_name=a.channel_name,
               reason=REASON_APPROVAL, recipient_email=email, kind=svc.kind_class(a.kind), action_ref=a.id)
        sent += 1
    return sent
