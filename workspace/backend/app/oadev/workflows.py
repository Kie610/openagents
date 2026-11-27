"""Workflows with approval gates (OAdev fork, prototype 7: T11).

Registered on the projects router (imported at the bottom of
projects_router.py), so main.py needs no new line.

    POST   /v1/projects/{id}/workflows {network, name, description?, steps, max_returns?}     owner action
    GET    /v1/projects/{id}/workflows?network=&include_archived=
    GET    /v1/oadev/workflows/{wid}?network=
    PUT    /v1/oadev/workflows/{wid} {network, expected_version, name?, description?, steps?, max_returns?}  owner action
    DELETE /v1/oadev/workflows/{wid}?network=                                    archive, owner action
    POST   /v1/oadev/workflows/{wid}/runs {network, channel?, note?}             start, owner action
    GET    /v1/projects/{id}/workflow-runs?network=&status=
    GET    /v1/oadev/workflow-runs/{rid}?network=                                (syncs first)
    POST   /v1/oadev/workflow-runs/{rid}/advance {network}                       owner action or the step's assignee
    POST   /v1/oadev/workflow-runs/{rid}/return {network, to_step, reason}       owner action
    POST   /v1/oadev/workflow-runs/{rid}/steps/{key}/skip {network, reason}      owner action
    POST   /v1/oadev/workflow-runs/{rid}/abort {network, reason?}                owner action
    GET    /v1/oadev/turn-gate?network=&channel=&agent=                          read-only judgement

Model (decisions §9):
- A definition is an ordered list of steps {key, title, phase,
  requires_approval, approval_floor, note}. A run keeps a snapshot of it.
- Serial steps plus returns only (D3). Returns are capped by max_returns
  (default 3); past the cap the run fails.
- Each step attempt is a row (run, step_key, attempt). Starting a step
  creates one prototype-4 task for the member assigned to the step's phase
  (D1); when nobody is assigned the run waits (waiting_assignee) and the
  owners are told. The step's progress is read from that task (D2): no
  second state machine.
- approval.synced is always recorded as system:workflow (whoever happened
  to trigger the sync did not decide); the deciding person is resolved_by.
- A finished task on a step that requires approval opens a gate
  (app.oadev.gates): an upstream `approvals` row that only a signed-in
  person can resolve (Q1). The run sees the decision by lazy sync — on
  reads, advance, turn-gate and every reminders/run pass — with
  conditional UPDATEs so two syncs never move it twice. Rejected → back to
  the same step (a new attempt and a new task).
- Owner advance does not skip work: a step whose task is not done is 409;
  skip needs a reason and never applies to a step that requires approval.
- Stopping power (D4): this module stops what goes through it (no next
  step, no next task while a gate is pending). It does NOT stop an agent's
  turn; GET /v1/oadev/turn-gate is the judgement the connector hook
  (prototype 7.5) will call. Until then, upstream's agent stop control is
  the emergency brake.
"""

import logging
import re
from datetime import timedelta, timezone
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalRequest, Channel, Workspace
from app.oadev import audit, gates
from app.oadev import workitems as wi
from app.oadev.delivery import deliver, resolve_channel
from app.oadev.models import PHASES, Project, ProjectAssignment, ProjectMember, ProjectTask, _now
from app.oadev.models import OadevWorkflowDefinition as WfDef
from app.oadev.models import OadevWorkflowRun as WfRun
from app.oadev.models import OadevWorkflowStep as WfStep
from app.oadev.projects_router import (
    _channel_by_name, _get_project, _is_uuid, _load_project, _load_view, _visible_channel, router,
)
from app.oadev.tasks import _label_for
from app.response import ResponseCode, json_response, success_response

logger = logging.getLogger(__name__)

SYSTEM = ("system", "workflow", "system:workflow")
FINAL = ("completed", "aborted", "failed")
OPEN = ("running", "waiting_approval", "waiting_assignee")
MAX_STEPS, MAX_RETURNS = 30, 20
_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
GATE_HINT = "This step waits for approval; a signed-in person decides it in Approvals (POST /v1/approvals/{id}/approve)"


class StepSpec(BaseModel):
    key: str
    phase: str
    title: Optional[str] = None
    requires_approval: bool = False
    approval_floor: Optional[str] = "any"
    note: Optional[str] = None


class DefCreate(BaseModel):
    network: str
    name: str
    description: Optional[str] = None
    steps: List[StepSpec]
    max_returns: Optional[int] = 3


class DefUpdate(BaseModel):
    network: str
    expected_version: int
    name: Optional[str] = None
    description: Optional[str] = None
    steps: Optional[List[StepSpec]] = None
    max_returns: Optional[int] = None


class RunStart(BaseModel):
    network: str
    channel: Optional[str] = None
    note: Optional[str] = None


class RunAct(BaseModel):
    network: str
    reason: Optional[str] = None


class RunReturn(BaseModel):
    network: str
    to_step: str
    reason: str


# ---------------------------------------------------------------------------
# Validation and lookups
# ---------------------------------------------------------------------------

def _clean_steps(steps: List[StepSpec]):
    """→ (list of dicts, error message | None)."""
    if not steps or len(steps) > MAX_STEPS:
        return None, f"steps: 1 to {MAX_STEPS}"
    out, seen = [], set()
    for s in steps:
        if not _KEY.match(s.key or "") or s.key in seen:
            return None, "step keys: unique, lowercase letters, digits, '_' or '-' (max 40)"
        if s.phase not in PHASES:
            return None, f"step phase must be one of {', '.join(PHASES)}"
        floor = s.approval_floor or "any"
        if floor not in gates.FLOORS:
            return None, f"approval_floor must be one of {', '.join(gates.FLOORS)}"
        seen.add(s.key)
        out.append({"key": s.key, "title": (s.title or s.key).strip()[:200], "phase": s.phase,
                    "requires_approval": bool(s.requires_approval), "approval_floor": floor,
                    "note": wi.clean_note(s.note)})
    return out, None


def _max_returns(v) -> Optional[int]:
    return None if v is None or not (0 <= int(v) <= MAX_RETURNS) else int(v)


def _get_def(db: Session, ctx, wid: str) -> Optional[WfDef]:
    if not _is_uuid(wid):
        return None
    return db.execute(select(WfDef).where(WfDef.id == wid, WfDef.workspace_id == ctx.workspace.id)).scalar_one_or_none()


def _get_run(db: Session, ctx, rid: str) -> Optional[WfRun]:
    if not _is_uuid(rid):
        return None
    return db.execute(select(WfRun).where(WfRun.id == rid, WfRun.workspace_id == ctx.workspace.id)).scalar_one_or_none()


def _specs(run: WfRun) -> list:
    return run.snapshot["steps"]


def _spec(run: WfRun, key: str) -> Optional[dict]:
    return next((s for s in _specs(run) if s["key"] == key), None)


def _index(run: WfRun, key: str) -> int:
    return next((i for i, s in enumerate(_specs(run)) if s["key"] == key), -1)


def _current(db: Session, run: WfRun) -> Optional[WfStep]:
    if not run.current_step:
        return None
    return db.execute(select(WfStep).where(WfStep.run_id == run.id, WfStep.step_key == run.current_step)
                      .order_by(WfStep.attempt.desc()).limit(1)).scalar_one_or_none()


def _next_attempt(db: Session, run: WfRun, key: str) -> int:
    n = db.execute(select(func.max(WfStep.attempt)).where(WfStep.run_id == run.id, WfStep.step_key == key)).scalar()
    return (n or 0) + 1


def _assignee(db: Session, project: Project, phase: str) -> Optional[ProjectMember]:
    """D1: the member holding the project's assignment for this phase."""
    a = db.execute(select(ProjectAssignment).where(ProjectAssignment.project_id == project.id,
                                                   ProjectAssignment.phase == phase)).scalar_one_or_none()
    return db.get(ProjectMember, a.member_id) if a is not None else None


def _rec(db: Session, ctx, run: WfRun, action: str, *, diff=None, reason=None, target=("workflow_run", None)):
    kind, tid = target
    tid = tid or run.id
    if ctx is not None:
        audit.record(db, ctx, action, kind, tid, project_id=run.project_id, diff=diff, reason=reason)
    else:
        audit.record(db, None, action, kind, tid, project_id=run.project_id, diff=diff, reason=reason,
                     workspace_id=run.workspace_id, actor=SYSTEM)


def _claim(db: Session, row: WfStep, expected: str, values: dict) -> bool:
    """Move a step row only from the state we read (a concurrent sync loses)."""
    res = db.execute(update(WfStep).where(WfStep.id == row.id, WfStep.status == expected).values(**values)
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    for k, v in values.items():
        setattr(row, k, v)
    return True


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class _Notices(list):
    """Messages to send after the commit (delivery commits on its own)."""

    def flush(self):
        for fn in self:
            try:
                fn()
            except Exception:  # noqa: BLE001 — the state change is committed already
                logger.warning("oadev workflow: notice failed", exc_info=True)
        self.clear()


def _owners(db: Session, project: Project) -> list:
    return db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                  ProjectMember.role == "owner")).scalars().all()


def _spawn_task(db, ctx, run, project, row, spec, member, notices):
    t = ProjectTask(
        project_id=project.id, title=f"{run.snapshot['name']}: {spec['title']}"[:200], phase=spec["phase"],
        note=spec.get("note"), member_id=member.id, assignee_label=_label_for(db, member), channel_id=run.channel_id,
        created_by="system:workflow", requested_by=run.started_by, status="requested")
    db.add(t)
    db.flush()
    row.task_id = t.id
    db.execute(update(WfStep).where(WfStep.id == row.id).values(task_id=t.id).execution_options(synchronize_session=False))
    _rec(db, ctx, run, "task.create", target=("task", t.id),
         diff=audit.created({"title": t.title, "phase": t.phase, "member_id": member.id, "assignee": t.assignee_label,
                             "status": "requested", "run_id": run.id, "step_key": spec["key"]}))
    ws = db.get(Workspace, run.workspace_id)
    notices.append(lambda: deliver(
        db, ws, project, [member],
        wi.compose(project, t, member, f"ワークフロー「{run.snapshot['name']}」のステップ「{spec['title']}」を依頼しました。"
                                       "受諾か辞退で返事をし、終わったら complete してください。"),
        title=f"{project.name}: ワークフローのステップ「{spec['title']}」",
        meta={"kind": "task", "task_id": t.id, "project_id": project.id, "run_id": run.id}, channel_id=t.channel_id))
    return t


def _ensure_task(db, ctx, run, project, row, spec, notices) -> bool:
    member = _assignee(db, project, spec["phase"])
    if member is None:
        if run.status != "waiting_assignee":
            run.status = "waiting_assignee"
            _rec(db, ctx, run, "workflow.run.waiting_assignee", diff={"status": ["running", "waiting_assignee"]},
                 reason=f"no assignment for phase {spec['phase']}")
            ws = db.get(Workspace, run.workspace_id)
            owners = _owners(db, project)
            notices.append(lambda: deliver(
                db, ws, project, owners,
                f"ワークフロー「{run.snapshot['name']}」のステップ「{spec['title']}」の担当が決まっていません。"
                f"工程「{wi.phase_label(spec['phase'])}」の割当てを作ってください。",
                title=f"{project.name}: ワークフローの担当待ち", meta={"kind": "workflow", "run_id": run.id},
                channel_id=run.channel_id))
        return False
    _spawn_task(db, ctx, run, project, row, spec, member, notices)
    if run.status == "waiting_assignee":
        run.status = "running"
    return True


def _activate(db, ctx, run, project, key, notices) -> WfStep:
    attempt = _next_attempt(db, run, key)
    row = WfStep(run_id=run.id, step_key=key, attempt=attempt, status="active", started_at=_now())
    db.add(row)
    db.flush()  # UNIQUE(run, step_key, attempt) stops a double activation
    run.current_step = key
    _rec(db, ctx, run, "workflow.step.activate", diff={"step": [None, key], "attempt": [None, attempt]})
    _ensure_task(db, ctx, run, project, row, _spec(run, key), notices)
    return row


def _finish(db, ctx, run, project, key, notices):
    i = _index(run, key)
    if i + 1 >= len(_specs(run)):
        run.status = "completed"
        run.finished_at = _now()
        _rec(db, ctx, run, "workflow.run.complete", diff={"status": ["running", "completed"]})
        return
    run.status = "running"
    _activate(db, ctx, run, project, _specs(run)[i + 1]["key"], notices)


def _return_to(db, ctx, run, project, from_key, to_key, reason, notices):
    if run.return_count >= int(run.snapshot.get("max_returns", 3)):
        run.status = "failed"
        run.finished_at = _now()
        _rec(db, ctx, run, "workflow.run.failed", reason=reason,
             diff={"status": ["running", "failed"], "return_count": [run.return_count, run.return_count]})
        return
    run.return_count += 1
    _rec(db, ctx, run, "workflow.step.return", reason=reason,
         diff={"step": [from_key, to_key], "return_count": [run.return_count - 1, run.return_count]})
    run.status = "running"
    _activate(db, ctx, run, project, to_key, notices)


def _release_holds(db: Session, run: WfRun, a: ApprovalRequest, outcome: str, notices: _Notices) -> None:
    """Prototype 8: re-wake agents whose turns the connector held for this gate.
    The connector's in-memory queue may be gone (restart), so the message is
    named again in a targeted system post."""
    from app.oadev.models import OadevTurnHold
    holds = db.execute(select(OadevTurnHold).where(OadevTurnHold.run_id == run.id,
                                                   OadevTurnHold.released_at.is_(None))).scalars().all()
    if not holds:
        return
    now = _now()
    by_agent = {}
    for h in holds:
        h.released_at = now
        h.outcome = outcome
        by_agent.setdefault(h.agent_name, []).append(h.event_id)
    _rec(db, None, run, f"routing.hold_{outcome}", diff={"agents": [None, sorted(by_agent)],
                                                          "events": [None, sorted(e for v in by_agent.values() for e in v)]})
    ch = db.get(Channel, holds[0].channel_id)
    ws = db.get(Workspace, run.workspace_id)
    if ch is None:
        return
    from app.oadev.delivery import _ensure_channel_member, _post
    for agent, events in by_agent.items():
        if outcome == "resumed":
            text = (f"@{agent} ワークフロー「{run.snapshot['name']}」の承認が出ました。承認待ちで保留していた依頼"
                    f"（投稿 {', '.join(events)}）を、まだ処理していなければ再開してください。")
        else:
            text = (f"@{agent} ワークフロー「{run.snapshot['name']}」の承認は却下されました。保留していた依頼"
                    f"（投稿 {', '.join(events)}）は破棄してください。")
        meta = {"kind": "turn_hold", "outcome": outcome, "run_id": run.id, "held_events": events}
        notices.append(lambda c=ch, t=text, ag=agent, m=meta: (_ensure_channel_member(db, c, ag), db.commit(),
                                                               _post(db, ws, c, t, [ag], m)))


def sync_run(db: Session, ctx, run: WfRun, notices: _Notices) -> bool:
    """Move the run as far as the tasks and approvals allow. True if anything moved.
    Caller commits (then flushes notices)."""
    if run.status in FINAL:
        return False
    project = db.get(Project, run.project_id)
    moved = False
    for _ in range(4 * len(_specs(run)) + 4):
        row = _current(db, run)
        if row is None:
            return moved
        spec = _spec(run, row.step_key)
        now = _now()
        if row.status == "active":
            if row.task_id is None or db.get(ProjectTask, row.task_id) is None:
                if row.task_id is not None:  # the task was deleted: start a fresh one
                    row.task_id = None
                if not _ensure_task(db, ctx, run, project, row, spec, notices):
                    return moved
                return True
            t = db.get(ProjectTask, row.task_id)
            if t.status != "done":
                return moved
            if spec.get("requires_approval"):
                if not _claim(db, row, "active", {"status": "waiting_approval"}):
                    return moved
                member = db.get(ProjectMember, t.member_id) if t.member_id else None
                ch = resolve_channel(db, project, run.channel_id)
                a = gates.open_gate(db, db.get(Workspace, run.workspace_id), project, ch,
                                    run_name=run.snapshot["name"], step=spec, run_id=run.id,
                                    requested_by=member.agent_name if member is not None and member.member_kind == "agent" else None)
                db.execute(update(WfStep).where(WfStep.id == row.id).values(approval_id=a.id)
                           .execution_options(synchronize_session=False))
                row.approval_id = a.id
                run.status = "waiting_approval"
                _rec(db, ctx, run, "workflow.step.waiting_approval",
                     diff={"step": [row.step_key, row.step_key], "approval_id": [None, a.id],
                           "required_role": [None, a.required_role]})
                moved = True
                continue
            if not _claim(db, row, "active", {"status": "done", "finished_at": now}):
                return moved
            _rec(db, ctx, run, "workflow.step.done", diff={"step": [row.step_key, row.step_key],
                                                           "status": ["active", "done"]})
            _finish(db, ctx, run, project, row.step_key, notices)
            moved = True
        elif row.status == "waiting_approval":
            a = db.get(ApprovalRequest, row.approval_id) if row.approval_id else None
            if a is None or a.status == "pending":
                return moved
            if a.status == "approved":
                if not _claim(db, row, "waiting_approval", {"status": "done", "finished_at": now}):
                    return moved
                _rec(db, None, run, "approval.synced", target=("approval", a.id), reason=a.note,
                     diff={"status": ["pending", "approved"], "resolved_by": [None, a.resolved_by], "run_id": [None, run.id]})
                _release_holds(db, run, a, "resumed", notices)
                _finish(db, ctx, run, project, row.step_key, notices)
            else:  # rejected / expired → back to the same step, new attempt
                if not _claim(db, row, "waiting_approval", {"status": "returned", "finished_at": now}):
                    return moved
                _rec(db, None, run, "approval.synced", target=("approval", a.id), reason=a.note,
                     diff={"status": ["pending", a.status], "resolved_by": [None, a.resolved_by], "run_id": [None, run.id]})
                _release_holds(db, run, a, "discarded", notices)
                _return_to(db, ctx, run, project, row.step_key, row.step_key, f"approval {a.status}", notices)
            moved = True
        else:
            return moved
    return moved


def _sync_commit(db: Session, ctx, run: WfRun) -> None:
    notices = _Notices()
    try:
        sync_run(db, ctx, run, notices)
        run.updated_at = _now()
        db.commit()
    except IntegrityError:  # a concurrent sync activated the step first
        db.rollback()
        notices.clear()
    db.refresh(run)
    notices.flush()


def sync_workspace(db: Session, workspace, now=None) -> list:
    """reminders/run hook: sync open runs, then remind approvers of gates
    pending past the 'requested' stall threshold (D5; people's inbox)."""
    from app.oadev.stall import interval, max_reminders, stall_hours
    report = []
    runs = db.execute(select(WfRun).where(WfRun.workspace_id == workspace.id, WfRun.status.in_(OPEN))).scalars().all()
    for run in runs:
        before = (run.status, run.current_step)
        _sync_commit(db, None, run)
        if (run.status, run.current_step) != before:
            report.append({"kind": "workflow", "run_id": run.id, "step": "synced", "status": run.status})
    now = now or _now()
    wait = timedelta(hours=stall_hours()["requested"])
    gap = interval()
    rows = db.execute(select(WfStep, WfRun).join(WfRun, WfRun.id == WfStep.run_id).where(
        WfRun.workspace_id == workspace.id, WfRun.status == "waiting_approval",
        WfStep.status == "waiting_approval")).all()
    for row, run in rows:
        a = db.get(ApprovalRequest, row.approval_id) if row.approval_id else None
        if a is None or a.status != "pending" or (row.remind_count or 0) >= max_reminders():
            continue
        since = row.last_reminded_at or a.created_at
        if since is not None and since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        due = gap if row.last_reminded_at else wait
        if since is None or now - since < due:
            continue
        res = db.execute(update(WfStep).where(WfStep.id == row.id, WfStep.remind_count == (row.remind_count or 0))
                         .values(remind_count=(row.remind_count or 0) + 1, last_reminded_at=now)
                         .execution_options(synchronize_session=False))
        if res.rowcount != 1:
            db.rollback()
            continue
        project = db.get(Project, run.project_id)
        sent = gates.notify_approvers(db, workspace, project, a, title=f"{project.name}: 承認が止まっています",
                                      lead=f"催促 {(row.remind_count or 0) + 1}/{max_reminders()}: {a.action}")
        _rec(db, None, run, "approval.reminded", target=("approval", a.id),
             diff={"remind_count": [row.remind_count or 0, (row.remind_count or 0) + 1]})
        db.commit()
        report.append({"kind": "workflow", "run_id": run.id, "step": "approval_reminder", "approval_id": a.id,
                       "notified": sent})
    return report


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _def_out(d: WfDef) -> dict:
    return {"id": d.id, "project_id": d.project_id, "name": d.name, "description": d.description, "steps": d.steps,
            "version": d.version, "max_returns": d.max_returns, "status": d.status, "created_by": d.created_by,
            "created_at": wi.iso(d.created_at), "updated_by": d.updated_by, "updated_at": wi.iso(d.updated_at)}


def _row_out(db: Session, row: WfStep) -> dict:
    t = db.get(ProjectTask, row.task_id) if row.task_id else None
    a = db.get(ApprovalRequest, row.approval_id) if row.approval_id else None
    return {
        "step_key": row.step_key, "attempt": row.attempt, "status": row.status, "note": row.note,
        "started_at": wi.iso(row.started_at), "finished_at": wi.iso(row.finished_at),
        "task": {"id": t.id, "title": t.title, "status": t.status, "assignee": t.assignee_label} if t else None,
        "approval": {"id": a.id, "status": a.status, "required_role": a.required_role, "resolved_by": a.resolved_by,
                     "remind_count": row.remind_count} if a else None,
    }


def _run_out(db: Session, ctx, run: WfRun, *, detail=True) -> dict:
    ch = db.get(Channel, run.channel_id) if run.channel_id else None
    out = {
        "id": run.id, "project_id": run.project_id, "definition_id": run.definition_id,
        "definition_version": run.definition_version, "name": run.snapshot.get("name"), "status": run.status,
        "current_step": run.current_step, "return_count": run.return_count,
        "max_returns": run.snapshot.get("max_returns"), "channel": ch.name if ch is not None else None,
        "note": run.note, "started_by": run.started_by, "started_at": wi.iso(run.started_at),
        "finished_at": wi.iso(run.finished_at),
    }
    if detail:
        rows = db.execute(select(WfStep).where(WfStep.run_id == run.id)
                          .order_by(WfStep.started_at, WfStep.attempt)).scalars().all()
        latest = {}
        for r in rows:
            latest[r.step_key] = r
        out["steps"] = [{**s, "state": _row_out(db, latest[s["key"]]) if s["key"] in latest else None}
                        for s in _specs(run)]
        out["attempts"] = [_row_out(db, r) for r in rows]
        out["snapshot"] = run.snapshot
    return out


# ---------------------------------------------------------------------------
# Definitions
# ---------------------------------------------------------------------------

def _manage_or_403(db, ctx, project):
    return None if wi.can_manage(db, ctx, project) else json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)


@router.post("/projects/{project_id}/workflows")
def create_workflow(project_id: str, body: DefCreate, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    err = _manage_or_403(db, ctx, project)
    if err:
        return err
    name = (body.name or "").strip()[:120]
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, "name is required")
    steps, problem = _clean_steps(body.steps)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    mr = _max_returns(3 if body.max_returns is None else body.max_returns)
    if mr is None:
        return json_response(ResponseCode.BAD_REQUEST, f"max_returns: 0 to {MAX_RETURNS}")
    d = WfDef(workspace_id=ctx.workspace.id, project_id=project.id, name=name, description=wi.clean_note(body.description),
              steps=steps, version=1, max_returns=mr, status="active", created_by=ctx.viewer.label,
              updated_by=ctx.viewer.label)
    db.add(d)
    db.flush()
    audit.record(db, ctx, "workflow.create", "workflow_definition", d.id, project_id=project.id,
                 diff=audit.created({"name": name, "steps": [s["key"] for s in steps], "version": 1, "max_returns": mr}))
    db.commit()
    return success_response({"workflow": _def_out(d)})


@router.get("/projects/{project_id}/workflows")
def list_workflows(project_id: str, network: str = Query(...), include_archived: Optional[str] = Query(None),
                   db: Session = Depends(get_db), x_workspace_token: Optional[str] = Header(None),
                   authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    q = select(WfDef).where(WfDef.project_id == project.id)
    if str(include_archived).lower() not in ("1", "true"):
        q = q.where(WfDef.status == "active")
    # U6: can_manage says what the owner-action routes accept (the UI does not judge rights itself)
    return success_response({"workflows": [_def_out(d) for d in db.execute(q.order_by(WfDef.created_at)).scalars()],
                             "can_manage": wi.can_manage(db, ctx, project)})


def _load_def(db, network, token, authorization, wid, *, manage=False):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, None, err
    d = _get_def(db, ctx, wid)
    if d is None:
        return None, None, None, json_response(ResponseCode.NOT_FOUND, "Workflow not found")
    project = db.get(Project, d.project_id)
    if manage:
        err = _manage_or_403(db, ctx, project)
        if err:
            return None, None, None, err
    return ctx, d, project, None


@router.get("/oadev/workflows/{wid}")
def get_workflow(wid: str, network: str = Query(...), db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, d, project, err = _load_def(db, network, x_workspace_token, authorization, wid)
    return err or success_response({"workflow": _def_out(d)})


@router.put("/oadev/workflows/{wid}")
def update_workflow(wid: str, body: DefUpdate, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, d, project, err = _load_def(db, body.network, x_workspace_token, authorization, wid, manage=True)
    if err:
        return err
    if d.status != "active":
        return json_response(ResponseCode.CONFLICT, "This workflow is archived")
    if body.expected_version != d.version:
        return json_response(ResponseCode.CONFLICT, f"expected_version is stale; current is {d.version}",
                             data={"version": d.version})
    fields = body.model_fields_set
    values = {}
    if "name" in fields and body.name is not None:
        name = body.name.strip()[:120]
        if not name:
            return json_response(ResponseCode.BAD_REQUEST, "name is required")
        values["name"] = name
    if "description" in fields:
        values["description"] = wi.clean_note(body.description)
    if "steps" in fields and body.steps is not None:
        steps, problem = _clean_steps(body.steps)
        if problem:
            return json_response(ResponseCode.BAD_REQUEST, problem)
        values["steps"] = steps
    if "max_returns" in fields and body.max_returns is not None:
        mr = _max_returns(body.max_returns)
        if mr is None:
            return json_response(ResponseCode.BAD_REQUEST, f"max_returns: 0 to {MAX_RETURNS}")
        values["max_returns"] = mr
    diff = audit.changes({k: getattr(d, k) for k in values}, values)
    if "steps" in diff:  # keys only; the full definition stays in the row / run snapshots
        diff["steps"] = [[s["key"] for s in d.steps], [s["key"] for s in values["steps"]]]
    if not diff:
        return success_response({"workflow": _def_out(d), "changed": False})
    diff["version"] = [d.version, d.version + 1]
    res = db.execute(update(WfDef).where(WfDef.id == d.id, WfDef.version == d.version)
                     .values(**values, version=d.version + 1, updated_by=ctx.viewer.label, updated_at=_now())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The workflow changed meanwhile; reload and retry")
    audit.record(db, ctx, "workflow.update", "workflow_definition", d.id, project_id=d.project_id, diff=diff)
    db.commit()
    db.refresh(d)
    return success_response({"workflow": _def_out(d), "changed": True})


@router.delete("/oadev/workflows/{wid}")
def archive_workflow(wid: str, network: str = Query(...), db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, d, project, err = _load_def(db, network, x_workspace_token, authorization, wid, manage=True)
    if err:
        return err
    if d.status != "archived":
        audit.record(db, ctx, "workflow.archive", "workflow_definition", d.id, project_id=d.project_id,
                     diff={"status": [d.status, "archived"]})
        d.status = "archived"
        d.updated_by = ctx.viewer.label
        d.updated_at = _now()
        db.commit()
    return success_response({"workflow": _def_out(d)})


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

@router.post("/oadev/workflows/{wid}/runs")
def start_run(wid: str, body: RunStart, db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Owner action: a run creates tasks for other members (the prototype-4 D4 line)."""
    ctx, d, project, err = _load_def(db, body.network, x_workspace_token, authorization, wid, manage=True)
    if err:
        return err
    if d.status != "active":
        return json_response(ResponseCode.CONFLICT, "This workflow is archived")
    channel_id = None
    if body.channel:
        ch = _channel_by_name(db, ctx, body.channel)
        if not _visible_channel(db, ctx, ch):
            return json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
        channel_id = ch.id
    else:
        ch = resolve_channel(db, project)
        channel_id = ch.id if ch is not None else None
    run = WfRun(workspace_id=ctx.workspace.id, project_id=project.id, definition_id=d.id, definition_version=d.version,
                snapshot={"name": d.name, "steps": d.steps, "max_returns": d.max_returns}, channel_id=channel_id,
                status="running", note=wi.clean_note(body.note), started_by=ctx.viewer.label)
    db.add(run)
    db.flush()
    audit.record(db, ctx, "workflow.run.start", "workflow_run", run.id, project_id=project.id,
                 diff=audit.created({"workflow_id": d.id, "version": d.version, "channel_id": channel_id}))
    notices = _Notices()
    _activate(db, ctx, run, project, d.steps[0]["key"], notices)
    db.commit()
    notices.flush()
    db.refresh(run)
    return success_response({"run": _run_out(db, ctx, run)})


@router.get("/projects/{project_id}/workflow-runs")
def list_runs(project_id: str, network: str = Query(...), status: Optional[str] = Query(None),
              db: Session = Depends(get_db), x_workspace_token: Optional[str] = Header(None),
              authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    q = select(WfRun).where(WfRun.project_id == project.id)
    if status:
        q = q.where(WfRun.status.in_([s.strip() for s in status.split(",") if s.strip()]))
    runs = db.execute(q.order_by(WfRun.started_at.desc()).limit(200)).scalars().all()
    return success_response({"runs": [_run_out(db, ctx, r, detail=False) for r in runs],
                             "can_manage": wi.can_manage(db, ctx, project)})


def _load_run(db, network, token, authorization, rid):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, None, err
    run = _get_run(db, ctx, rid)
    if run is None:
        return None, None, None, json_response(ResponseCode.NOT_FOUND, "Workflow run not found")
    return ctx, run, db.get(Project, run.project_id), None


@router.get("/oadev/workflow-runs/{rid}")
def get_run(rid: str, network: str = Query(...), db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, run, project, err = _load_run(db, network, x_workspace_token, authorization, rid)
    if err:
        return err
    _sync_commit(db, ctx, run)
    return success_response({"run": _run_out(db, ctx, run), "can_manage": wi.can_manage(db, ctx, project)})


@router.post("/oadev/workflow-runs/{rid}/advance")
def advance_run(rid: str, body: RunAct, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Sync, and say why nothing moved. Never skips work (use skip, with a reason)."""
    ctx, run, project, err = _load_run(db, body.network, x_workspace_token, authorization, rid)
    if err:
        return err
    row = _current(db, run)
    t = db.get(ProjectTask, row.task_id) if row is not None and row.task_id else None
    member = db.get(ProjectMember, t.member_id) if t is not None and t.member_id else None
    if not (wi.can_manage(db, ctx, project) or wi.caller_is(db, ctx, member)):
        return json_response(ResponseCode.FORBIDDEN, "Only a project owner, an admin, bit or the step's assignee can advance")
    if run.status in FINAL:
        return json_response(ResponseCode.CONFLICT, f"The run is {run.status}")
    notices = _Notices()
    try:
        moved = sync_run(db, ctx, run, notices)
        db.commit()
    except IntegrityError:
        db.rollback()
        notices.clear()
        moved = False
    notices.flush()
    db.refresh(run)
    if not moved:
        if run.status == "waiting_approval":
            return json_response(ResponseCode.CONFLICT, GATE_HINT, data={"run": _run_out(db, ctx, run)})
        if run.status == "waiting_assignee":
            return json_response(ResponseCode.CONFLICT, "No member holds the assignment for this step's phase",
                                 data={"run": _run_out(db, ctx, run)})
        return json_response(ResponseCode.CONFLICT,
                             "The step's task is not done yet; finish the task (or, as an owner, skip with a reason)",
                             data={"run": _run_out(db, ctx, run)})
    return success_response({"run": _run_out(db, ctx, run)})


@router.post("/oadev/workflow-runs/{rid}/return")
def return_run(rid: str, body: RunReturn, db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, run, project, err = _load_run(db, body.network, x_workspace_token, authorization, rid)
    if err:
        return err
    err = _manage_or_403(db, ctx, project)
    if err:
        return err
    reason = wi.clean_note(body.reason)
    if not reason:
        return json_response(ResponseCode.BAD_REQUEST, "reason is required")
    if run.status in FINAL:
        return json_response(ResponseCode.CONFLICT, f"The run is {run.status}")
    row = _current(db, run)
    to_i, cur_i = _index(run, body.to_step), _index(run, run.current_step or "")
    if to_i < 0 or to_i > cur_i:
        return json_response(ResponseCode.BAD_REQUEST, "to_step must be the current step or an earlier one")
    if run.return_count >= int(run.snapshot.get("max_returns", 3)):
        return json_response(ResponseCode.CONFLICT, "This run has used all its returns (max_returns)")
    # A pending approval of the step being left stays in upstream Approvals (agents cannot resolve it).
    if row is None or row.status not in ("active", "waiting_approval") or \
            not _claim(db, row, row.status, {"status": "returned", "finished_at": _now(), "note": reason}):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The step changed meanwhile; reload and retry")
    notices = _Notices()
    try:
        _return_to(db, ctx, run, project, row.step_key, body.to_step, reason, notices)
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The step changed meanwhile; reload and retry")
    notices.flush()
    db.refresh(run)
    return success_response({"run": _run_out(db, ctx, run)})


@router.post("/oadev/workflow-runs/{rid}/steps/{key}/skip")
def skip_step(rid: str, key: str, body: RunAct, db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, run, project, err = _load_run(db, body.network, x_workspace_token, authorization, rid)
    if err:
        return err
    err = _manage_or_403(db, ctx, project)
    if err:
        return err
    reason = wi.clean_note(body.reason)
    if not reason:
        return json_response(ResponseCode.BAD_REQUEST, "reason is required")
    if run.status in FINAL:
        return json_response(ResponseCode.CONFLICT, f"The run is {run.status}")
    if key != run.current_step:
        return json_response(ResponseCode.BAD_REQUEST, "Only the current step can be skipped")
    spec = _spec(run, key)
    if spec.get("requires_approval"):
        return json_response(ResponseCode.CONFLICT, "A step that requires approval cannot be skipped")
    row = _current(db, run)
    if row is None or not _claim(db, row, "active", {"status": "skipped", "finished_at": _now(), "note": reason}):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The step changed meanwhile; reload and retry")
    _rec(db, ctx, run, "workflow.step.skip", reason=reason, diff={"step": [key, key], "status": ["active", "skipped"]})
    notices = _Notices()
    try:
        _finish(db, ctx, run, project, key, notices)
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The step changed meanwhile; reload and retry")
    notices.flush()
    db.refresh(run)
    return success_response({"run": _run_out(db, ctx, run)})


@router.post("/oadev/workflow-runs/{rid}/abort")
def abort_run(rid: str, body: RunAct, db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Stop the run. A pending approval stays in upstream Approvals (agents cannot resolve it)."""
    ctx, run, project, err = _load_run(db, body.network, x_workspace_token, authorization, rid)
    if err:
        return err
    err = _manage_or_403(db, ctx, project)
    if err:
        return err
    if run.status in FINAL:
        return json_response(ResponseCode.CONFLICT, f"The run is {run.status}")
    row = _current(db, run)
    if row is not None and row.status in ("active", "waiting_approval"):
        _claim(db, row, row.status, {"status": "aborted", "finished_at": _now()})
    _rec(db, ctx, run, "workflow.run.abort", reason=wi.clean_note(body.reason),
         diff={"status": [run.status, "aborted"]})
    run.status = "aborted"
    run.finished_at = _now()
    db.commit()
    db.refresh(run)
    return success_response({"run": _run_out(db, ctx, run)})


# ---------------------------------------------------------------------------
# Turn gate (the judgement the connector hook of prototype 7.5 will call)
# ---------------------------------------------------------------------------

@router.get("/oadev/turn-gate")
def turn_gate(network: str = Query(...), channel: str = Query(...), agent: Optional[str] = Query(None),
              event_id: Optional[str] = Query(None), client: Optional[str] = Query(None),
              unreachable_since: Optional[str] = Query(None), passed: Optional[int] = Query(None),
              db: Session = Depends(get_db), x_workspace_token: Optional[str] = Header(None),
              authorization: Optional[str] = Header(None)):
    """allowed=false while a run driven in this channel waits for approval.
    The proxy agent (bit) stays allowed so it can relay; everyone else waits.
    Prototype 8: the connector hook (client=oadev-gate/…) calls this before
    every turn. A held turn (with event_id) is recorded in oadev_turn_holds so
    the agent is re-woken when the gate opens; a client that could not reach
    us reports unreachable_since / passed, audited as routing.turn_gate_fail_open."""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if unreachable_since:
        audit.record(db, ctx, "routing.turn_gate_fail_open", "agent", agent or ctx.viewer.agent_name,
                     diff={"unreachable_since": [None, unreachable_since[:40]], "passed": [None, passed or 0]},
                     reason=f"client {client or '?'} channel {channel}")
        db.commit()
    ch = _channel_by_name(db, ctx, channel) if not _is_uuid(channel) else db.get(Channel, channel)
    if ch is None or str(ch.workspace_id) != ctx.wid:
        return success_response({"allowed": True, "reasons": []})
    runs = db.execute(select(WfRun).where(WfRun.workspace_id == ctx.workspace.id, WfRun.channel_id == ch.id,
                                          WfRun.status == "waiting_approval")).scalars().all()
    reasons = []
    for run in runs:
        _sync_commit(db, None, run)  # a decision taken in Approvals lifts the gate at once
        if run.status != "waiting_approval":
            continue
        row = _current(db, run)
        reasons.append({"run_id": run.id, "project_id": run.project_id, "step_key": run.current_step,
                        "approval_id": row.approval_id if row else None, "reason": GATE_HINT})
    exempt = bool(agent) and agent in wi.proxy_agents()
    allowed = not reasons or exempt
    if not allowed and agent and event_id and (ctx.viewer.agent_name in (None, agent)):
        from app.oadev.models import OadevTurnHold
        exists = db.execute(select(OadevTurnHold.id).where(OadevTurnHold.agent_name == agent,
                                                           OadevTurnHold.event_id == event_id)).first()
        if not exists:
            db.add(OadevTurnHold(workspace_id=ctx.workspace.id, channel_id=ch.id, agent_name=agent,
                                 event_id=event_id[:200], run_id=reasons[0]["run_id"],
                                 approval_id=reasons[0]["approval_id"]))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
    return success_response({"allowed": allowed, "reasons": reasons, "exempt": exempt,
                             "enforced": bool(client and client.startswith("oadev-gate/"))})
