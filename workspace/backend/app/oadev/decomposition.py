"""Decomposition of a task into verified sub-tasks (OAdev fork, prototype 9).

Registered on the projects router (imported at the bottom of
projects_router.py), so main.py needs no new line.

    POST /v1/projects/{id}/tasks/{tid}/decompose {network, items, note?, plan_doc?, confirmation?,
                                                   max_returns?, supersede?, adopt?, cancel?}
    GET  /v1/projects/{id}/tasks/{tid}/decomposition?network=          (syncs first)
    POST /v1/oadev/decompositions/{did}/confirm {network, note?}       agent-level confirmation
    POST /v1/oadev/decompositions/{did}/reject {network, reason}
    POST /v1/projects/{id}/tasks/{tid}/verify {network, result, note?, deliverable_doc?,
                                               deliverable_doc_version?, performer_label?}   (tid = sub-task)
    GET  /v1/projects/{id}/tasks/{tid}/verifications?network=
    POST /v1/projects/{id}/tasks/{tid}/close {network, reason}         owner action

The basic flow (decision §9, Kie): an agent decomposes and runs the work →
each sub-task is verified at hand-off and the items together answer the
parent's requirement → a person finally checks the parent.

- The parent task is the goal and is not changed by decomposing: its title,
  note and phase are frozen while a plan is live, and it cannot be deleted.
- A plan is a list of items; each item records which part of the parent's
  requirement it answers (`requirement`), so parent → item → task is
  traceable. Items become prototype-4 tasks only when the plan is confirmed,
  so nobody is woken by an unconfirmed plan.
- Confirmation: none | agent | person. A non-proxy agent that delegates to
  anyone but itself gets at least "agent" (prototype-4 D4 line). "agent" is a
  confirmation record (the requester / an owner checks the worker's report);
  "person" is an upstream approval opened through app.oadev.gates, decided
  only by signed-in people, and picked up by lazy sync.
- The task state machine is unchanged: a sub-task's `done` means "submitted".
  Verification (accepted / returned) is recorded separately; the verifier is
  the parent's assignee or an owner-action holder, never the sub-task's own
  assignee. A return opens the item's next attempt with a new task (no
  reopen), up to max_returns.
- A parent with unsettled items cannot complete (409, see workitems.act);
  an owner may close it with a reason (open items are cancelled).
- Final check (§10, Kie): once every item is settled the parent's result is
  checked before it may complete. A parent a person asked for needs a
  person's check (an upstream approval) unless a signed-in person explicitly
  set final_check "none"; a parent an agent asked for follows the plan's
  confirmation level (none / agent / person, never lower). Until the check
  is approved the parent's complete is 409; a rejected check keeps it open
  (re-plan with supersede, or close).
- Depth is limited to 3 levels and a plan to 20 items.
"""

import logging
import re
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalRequest, Workspace
from app.oadev import audit, gates
from app.oadev import workitems as wi
from app.oadev.delivery import deliver, resolve_channel
from app.oadev.models import (
    PHASES, UNFINISHED, DocReference, OadevDecompositionItem as Item, OadevTaskDecomposition as Decomp,
    OadevTaskVerification as Verification, Project, ProjectMember, ProjectTask, _now,
)
from app.oadev.projects_router import _is_uuid, _load_project, _load_view, router
from app.oadev.tasks import _label_for
from app.response import ResponseCode, json_response, success_response

logger = logging.getLogger(__name__)

MAX_DEPTH, MAX_ITEMS, MAX_RETURNS = 3, 20, 10
LIVE = ("pending_confirmation", "confirmed")
SETTLED = ("accepted", "cancelled")
_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
SYSTEM = ("system", "decomposition", "system:decomposition")


class ItemSpec(BaseModel):
    key: str
    title: str
    member_id: str
    requirement: Optional[str] = None
    phase: Optional[str] = None
    note: Optional[str] = None
    input_doc: Optional[str] = None
    input_doc_version: Optional[int] = None
    performer_label: Optional[str] = None
    after: Optional[List[str]] = None   # U9 B-6: predecessor item keys of the same plan


class DecomposeBody(BaseModel):
    network: str
    items: List[ItemSpec]
    note: Optional[str] = None
    plan_doc: Optional[str] = None
    confirmation: Optional[str] = None
    max_returns: Optional[int] = 3
    supersede: bool = False
    adopt: Optional[List[str]] = None   # item keys of the previous plan whose live tasks carry over
    cancel: Optional[List[str]] = None  # item keys of the previous plan to cancel
    final_check: Optional[str] = None   # none | agent | person (see final_check_for)


class ConfirmBody(BaseModel):
    network: str
    note: Optional[str] = None
    reason: Optional[str] = None


class VerifyBody(BaseModel):
    network: str
    result: str
    note: Optional[str] = None
    deliverable_doc: Optional[str] = None
    deliverable_doc_version: Optional[int] = None
    performer_label: Optional[str] = None


class FinalCheckBody(BaseModel):
    network: str
    result: str
    note: Optional[str] = None


class CloseBody(BaseModel):
    network: str
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _task(db: Session, project: Project, tid: str) -> Optional[ProjectTask]:
    if not _is_uuid(tid):
        return None
    return db.execute(select(ProjectTask).where(ProjectTask.id == tid, ProjectTask.project_id == project.id)
                      ).scalar_one_or_none()


def live_plan(db: Session, parent_id: str) -> Optional[Decomp]:
    return db.execute(select(Decomp).where(Decomp.parent_task_id == parent_id, Decomp.status.in_(LIVE))
                      .order_by(Decomp.version.desc()).limit(1)).scalar_one_or_none()


def latest_items(db: Session, d: Decomp) -> list:
    """The latest attempt of every item key, in plan order."""
    rows = db.execute(select(Item).where(Item.decomposition_id == d.id)
                      .order_by(Item.position, Item.item_key, Item.attempt)).scalars().all()
    latest = {}
    for r in rows:
        latest[r.item_key] = r
    return list(latest.values())


def item_of_task(db: Session, task_id: str) -> Optional[Item]:
    """The current item for a task: plans that were superseded are skipped (an
    adopted item shares its task with the old plan's row)."""
    return db.execute(select(Item).join(Decomp, Decomp.id == Item.decomposition_id)
                      .where(Item.task_id == task_id, Decomp.status != "superseded")
                      .order_by(Item.created_at.desc(), Item.attempt.desc()).limit(1)).scalar_one_or_none()


def depth_of(db: Session, task_id: str) -> int:
    """1 for a task that is nobody's sub-task, 2 for its children, ..."""
    depth, current, seen = 1, task_id, set()
    while current and current not in seen and depth <= MAX_DEPTH + 1:
        seen.add(current)
        it = item_of_task(db, current)
        if it is None:
            break
        d = db.get(Decomp, it.decomposition_id)
        current = d.parent_task_id if d else None
        depth += 1
    return depth


def blockers(db: Session, parent: ProjectTask) -> Optional[str]:
    """Why the parent cannot complete yet, or None (used by workitems.act)."""
    d = live_plan(db, parent.id)
    if d is None:
        return None
    if d.status == "pending_confirmation":
        return "The decomposition plan is not confirmed yet"
    open_items = [i.item_key for i in latest_items(db, d) if i.status not in SETTLED]
    if open_items:
        return f"Sub-tasks are not settled yet ({', '.join(open_items[:5])}); verify them, or close the task with a reason"
    if d.final_check != "none" and d.final_status != "approved":
        if d.final_status == "rejected":
            return "The final check returned this task; re-plan (supersede) or close it with a reason"
        who = "a person (in Approvals)" if d.final_check == "person" else "the task's requester or an owner"
        return f"Waiting for the final check by {who}"
    return None


# ---------------------------------------------------------------------------
# U9: predecessors (B-6) and the close-out of a checked parent (B-8)
# ---------------------------------------------------------------------------

def check_after(graph: dict) -> Optional[str]:
    """graph {key: [predecessor keys]} → an error, or None. Unknown keys, self links and cycles are refused."""
    for k, preds in graph.items():
        for p in preds:
            if p == k:
                return f"item {k}: an item cannot come after itself"
            if p not in graph:
                return f"item {k}: after names an unknown item ({p})"
    state = {}

    def visit(k) -> bool:
        if state.get(k) == 1:
            return True
        if state.get(k) == 2:
            return False
        state[k] = 1
        if any(visit(p) for p in graph[k]):
            return True
        state[k] = 2
        return False

    for k in graph:
        if visit(k):
            return "after: the items form a cycle"
    return None


def open_predecessors(db: Session, item: Item) -> list:
    """Keys of this item's predecessors (same plan, latest attempt) that are not settled yet."""
    keys = list(item.after_keys or [])
    if not keys:
        return []
    d = db.get(Decomp, item.decomposition_id)
    if d is None:
        return []
    latest = {i.item_key: i for i in latest_items(db, d)}
    return [k for k in keys if k in latest and latest[k].status not in SETTLED]


def item_stage(db: Session, item: Item) -> str:
    """U9 B-7: the stage an item is in, for the roll-up (done-but-unverified is never 'verified')."""
    if item.status == "accepted":
        return "verified"
    if item.status == "cancelled":
        return "cancelled"
    if item.status == "submitted":
        return "awaiting"
    t = db.get(ProjectTask, item.task_id) if item.task_id else None
    s = t.status if t is not None else "requested"
    return {"done": "awaiting", "in_progress": "in_progress", "accepted": "accepted"}.get(s, "todo")


def waiting_on(db: Session, task_id: str) -> list:
    """For a sub-task: the predecessor keys it still waits for (start is held until they settle)."""
    item = item_of_task(db, task_id)
    return open_predecessors(db, item) if item is not None else []


def checked_parent(db: Session, task: ProjectTask) -> bool:
    """A decomposed parent whose items settled and whose final check (if any) was approved: ready to close."""
    d = live_plan(db, task.id)
    return d is not None and d.status == "confirmed" and blockers(db, task) is None


def member_for_label(db: Session, project_id: str, label: Optional[str]) -> Optional[ProjectMember]:
    """The project member a principal label ('openagents:<agent>' / 'human:<email>') stands for."""
    from app.models import User
    if not label:
        return None
    kind, _, ref = label.partition(":")
    if kind == "openagents":
        return db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id,
                                                      ProjectMember.agent_name == ref)).scalars().first()
    if kind == "human":
        uid = db.execute(select(User.id).where(func.lower(User.email) == ref.lower())).scalars().first()
        return db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id,
                                                      ProjectMember.user_id == uid)).scalars().first() if uid else None
    return None


def ready_notice(db: Session, d: "Decomp", notices) -> None:
    """B-8: the final check passed — tell the requester and the parent's assignee (in #通知) it can be closed out."""
    parent = db.get(ProjectTask, d.parent_task_id)
    project = db.get(Project, d.project_id)
    if parent is None or project is None:
        return
    ws = db.get(Workspace, d.workspace_id)
    targets = [m for m in (db.get(ProjectMember, parent.member_id) if parent.member_id else None,
                           member_for_label(db, project.id, parent.requested_by)) if m is not None]
    targets = list({m.id: m for m in targets}.values())
    if not targets:
        return
    text = (f"「{parent.title}」は最終確認が済みました。完了にできます"
            f"（依頼者か担当が POST /v1/projects/{project.id}/tasks/{parent.id}/complete）。")
    notices.append(lambda: deliver(db, ws, project, targets, text, title=f"{project.name}: 「{parent.title}」を完了にできます",
                                   meta={"kind": "final_check_passed", "decomposition_id": d.id,
                                         "task_id": parent.id, "project_id": project.id}))


def requester_may_complete(db: Session, ctx, task: ProjectTask) -> bool:
    """B-8: once the final check is approved, the parent's requester may close it out too
    (the assignee always could). Never automatic: a person or agent presses it."""
    if task.status != "in_progress" or not task.requested_by or ctx.viewer.label != task.requested_by:
        return False
    d = live_plan(db, task.id)
    return d is not None and d.final_check != "none" and d.final_status == "approved" and checked_parent(db, task)


_RANK = {"none": 0, "agent": 1, "person": 2}


def person_origin(parent: ProjectTask) -> bool:
    return (parent.created_by or "").startswith("human:")


def final_check_for(ctx, db, project, parent: ProjectTask, requested: Optional[str], confirmation: str):
    """→ (level, error). A person's parent: person unless a signed-in person explicitly
    waives it ("none"); an agent's parent: the plan's confirmation level or stronger."""
    if requested is not None and requested not in _RANK:
        return None, "final_check must be none, agent or person"
    if person_origin(parent):
        if requested in (None, "person"):
            return "person", None
        if requested == "agent":
            return None, "a task a person asked for is finally checked by a person (or explicitly not at all)"
        if not wi.is_person(ctx) or not (wi.can_manage(db, ctx, project) or parent.created_by == ctx.viewer.label):
            return None, "only a signed-in person (the requester or an owner) can waive the final check"
        return "none", None
    level = confirmation
    if requested is not None and _RANK[requested] > _RANK[level]:
        level = requested
    return level, None


def frozen(db: Session, parent_id: str) -> bool:
    return live_plan(db, parent_id) is not None


def subtask_ids_query():
    """Every task that is (or was) an item of a plan: a sub-task, never listed as a peer of its parent."""
    return select(Item.task_id).where(Item.task_id.isnot(None))


def summaries(db: Session, task_ids: list) -> dict:
    """parent id → short summary of its live plan (for parent-level lists)."""
    if not task_ids:
        return {}
    out = {}
    for d in db.execute(select(Decomp).where(Decomp.parent_task_id.in_(task_ids), Decomp.status.in_(LIVE))
                        .order_by(Decomp.version)).scalars():
        items = latest_items(db, d)
        stages = {}
        for i in items:
            st = item_stage(db, i)
            stages[st] = stages.get(st, 0) + 1
        out[d.parent_task_id] = {
            "decomposition_id": d.id, "version": d.version, "status": d.status, "items": len(items),
            "settled": sum(1 for i in items if i.status in SETTLED),
            "stages": stages,   # U9 B-7: verified / awaiting / in_progress / accepted / todo / cancelled
            "open": [i.item_key for i in items if i.status not in SETTLED][:10],
            "final_check": d.final_check, "final_status": d.final_status,
        }
    return out


def parent_of(db: Session, task_id: str) -> Optional[ProjectTask]:
    it = item_of_task(db, task_id)
    d = db.get(Decomp, it.decomposition_id) if it else None
    return db.get(ProjectTask, d.parent_task_id) if d else None


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class _Notices(list):
    def flush(self):
        for fn in self:
            try:
                fn()
            except Exception:  # noqa: BLE001
                logger.warning("oadev decomposition: notice failed", exc_info=True)
        self.clear()


def _rec(db, ctx, d: Decomp, action: str, *, target=None, diff=None, reason=None):
    kind, tid = target or ("task", d.parent_task_id)
    if ctx is not None:
        audit.record(db, ctx, action, kind, tid, project_id=d.project_id, diff=diff, reason=reason)
    else:
        audit.record(db, None, action, kind, tid, project_id=d.project_id, diff=diff, reason=reason,
                     workspace_id=d.workspace_id, actor=SYSTEM)


def _doc_ref(db, ws_id, task_id: str, doc_id: Optional[str], version: Optional[int], relation: str, actor: str):
    if not doc_id:
        return
    exists = db.execute(select(DocReference.id).where(
        DocReference.from_kind == "task", DocReference.from_id == str(task_id), DocReference.to_doc_id == doc_id,
        DocReference.relation == relation)).first()
    if not exists:
        db.add(DocReference(workspace_id=ws_id, from_kind="task", from_id=str(task_id), to_doc_id=doc_id,
                            relation=relation, pinned_version=version, created_by=actor))


def _materialize(db, ctx, d: Decomp, item: Item, notices: _Notices):
    """The item becomes a prototype-4 task for its assignee (notice included)."""
    parent = db.get(ProjectTask, d.parent_task_id)
    project = db.get(Project, d.project_id)
    member = db.get(ProjectMember, item.assignee_member_id) if item.assignee_member_id else None
    if member is None:
        item.status = "cancelled"
        _rec(db, ctx, d, "task.decompose.item_unassigned", target=("decomposition_item", item.id),
             reason="the assignee left the project")
        return
    actor = ctx.viewer.label if ctx is not None else "system:decomposition"
    own = ctx is not None and wi.caller_is(db, ctx, member)
    note = item.note
    # N2 (usability test 2): a returned item's next attempt says so in its title, so two tasks with one title
    # are never side by side unexplained
    title = item.title if (item.attempt or 1) <= 1 else f"{item.title}（{item.attempt} 回目・差し戻し）"
    t = ProjectTask(project_id=project.id, title=title[:200], phase=item.phase, note=note,
                    member_id=member.id, assignee_label=item.assignee_label, channel_id=parent.channel_id if parent else None,
                    created_by=actor, requested_by=d.decomposed_by,
                    status="accepted" if own else "requested",
                    responded_at=_now() if own else None, responded_by=actor if own else None)
    db.add(t)
    db.flush()
    item.task_id = t.id
    item.status = "active"
    item.updated_at = _now()
    _doc_ref(db, d.workspace_id, t.id, item.input_doc_id, item.input_doc_version, "handoff_input", actor)
    _rec(db, ctx, d, "task.create", target=("task", t.id),
         diff=audit.created({"title": t.title, "member_id": member.id, "assignee": t.assignee_label, "status": t.status,
                             "parent_task_id": d.parent_task_id, "item_key": item.item_key, "attempt": item.attempt}))
    if not own:
        ws = db.get(Workspace, d.workspace_id)
        lead = (f"親タスク「{parent.title if parent else '?'}」を分解した項目「{item.item_key}」（{item.attempt} 回目）を依頼しました。"
                + (f"対応する要求: {item.requirement}。" if item.requirement else "")
                + "終わったら complete で提出してください。親の担当が検証します。")
        notices.append(lambda: deliver(db, ws, project, [member], wi.compose(project, t, member, lead),
                                       title=f"{project.name}: 分解されたタスク「{t.title}」",
                                       meta={"kind": "task", "task_id": t.id, "project_id": project.id,
                                             "decomposition_id": d.id}, channel_id=t.channel_id))


def _confirm(db, ctx, d: Decomp, by: str, notices: _Notices, note: Optional[str] = None):
    res = db.execute(update(Decomp).where(Decomp.id == d.id, Decomp.status == "pending_confirmation")
                     .values(status="confirmed", confirmed_by=by, confirmed_at=_now())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    d.status, d.confirmed_by, d.confirmed_at = "confirmed", by, _now()
    _rec(db, ctx, d, "task.decompose.confirm", target=("decomposition", d.id), reason=note,
         diff={"status": ["pending_confirmation", "confirmed"], "confirmed_by": [None, by]})
    for item in latest_items(db, d):
        if item.status == "planned":
            _materialize(db, ctx, d, item, notices)
    return True


def _settled_notice(db, d: Decomp, notices: _Notices):
    """Everything verified: tell the project's people the parent is ready for their final check (once)."""
    if d.settled_notified_at is not None:
        return
    items = latest_items(db, d)
    if not items or any(i.status not in SETTLED for i in items):
        return
    d.settled_notified_at = _now()
    parent = db.get(ProjectTask, d.parent_task_id)
    project = db.get(Project, d.project_id)
    ws = db.get(Workspace, d.workspace_id)
    if d.final_check == "none":
        d.final_status = "not_required"
    else:
        d.final_status = "pending"
        if d.final_check == "person":
            pm0 = db.get(ProjectMember, parent.member_id) if parent.member_id else None
            ch = resolve_channel(db, project, parent.channel_id)
            step = {"key": f"final-{d.version}", "title": f"「{parent.title}」の最終確認", "approval_floor": "any",
                    "note": "\n".join(f"- {i.item_key}: {i.status}" + (f" ← {i.requirement}" if i.requirement else "")
                                      for i in latest_items(db, d))}
            a = gates.open_gate(db, ws, project, ch, run_name=f"最終確認 {parent.title}", step=step, run_id=d.id,
                                requested_by=pm0.agent_name if pm0 is not None and pm0.member_kind == "agent" else None)
            d.final_approval_id = a.id
            if a.status == "rejected":
                d.final_status = "rejected"
        _rec(db, None, d, "task.final_check.opened", target=("task", parent.id),
             diff={"final_check": [None, d.final_check], "final_status": [None, d.final_status],
                   "approval_id": [None, d.final_approval_id]})
    people = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                    ProjectMember.member_kind == "human")).scalars().all()
    owners = [m for m in people if m.role == "owner"] or people
    targets = list(owners)
    pm = db.get(ProjectMember, parent.member_id) if parent and parent.member_id else None
    if pm is not None and pm not in targets:
        targets.append(pm)
    ask = {"none": "親の担当が完了にできます（最終確認は不要と指定されています）。",
           "agent": f"親の依頼者か owner が最終確認をしてください（POST /v1/oadev/decompositions/{d.id}/final-check）。",
           "person": "承認のカード（Approvals）で、人間が最終確認をしてください。確認が済むまで親は完了になりません。"}[d.final_check]
    lines = [f"親タスク「{parent.title}」の分解の項目がすべて検証されました。{ask}"]
    for i in items:
        lines.append(f"- {i.item_key}: {i.status}（{i.attempt} 回目）" + (f" ← 要求「{i.requirement}」" if i.requirement else ""))
    _rec(db, None, d, "task.decompose.settled", target=("decomposition", d.id),
         diff={"items": [None, {i.item_key: i.status for i in items}]})
    notices.append(lambda: deliver(db, ws, project, targets, "\n".join(lines),
                                   title=f"{project.name}: 「{parent.title}」の最終確認",
                                   meta={"kind": "decomposition_settled", "decomposition_id": d.id,
                                         "task_id": parent.id, "project_id": project.id},
                                   channel_id=parent.channel_id))


def sync_plan(db: Session, ctx, d: Decomp, notices: _Notices) -> bool:
    """Lazy sync: person confirmations from upstream approvals, submitted sub-tasks."""
    moved = False
    if d.status == "pending_confirmation" and d.confirmation == "person" and d.approval_id:
        a = db.get(ApprovalRequest, d.approval_id)
        if a is not None and a.status == "approved":
            moved = _confirm(db, None, d, a.resolved_by or "person", notices, note=a.note) or moved
        elif a is not None and a.status in ("rejected", "expired"):
            res = db.execute(update(Decomp).where(Decomp.id == d.id, Decomp.status == "pending_confirmation")
                             .values(status="rejected").execution_options(synchronize_session=False))
            if res.rowcount == 1:
                d.status = "rejected"
                _rec(db, None, d, "task.decompose.reject", target=("decomposition", d.id), reason=a.note,
                     diff={"status": ["pending_confirmation", "rejected"], "resolved_by": [None, a.resolved_by]})
                moved = True
    if d.status == "confirmed":
        for item in latest_items(db, d):
            if item.status == "active" and item.task_id:
                t = db.get(ProjectTask, item.task_id)
                if t is not None and t.status == "done":
                    res = db.execute(update(Item).where(Item.id == item.id, Item.status == "active")
                                     .values(status="submitted", updated_at=_now())
                                     .execution_options(synchronize_session=False))
                    if res.rowcount == 1:
                        item.status = "submitted"
                        _rec(db, None, d, "task.decompose.submitted", target=("task", t.id),
                             diff={"item_status": ["active", "submitted"], "item_key": [None, item.item_key]})
                        moved = True
        _settled_notice(db, d, notices)
        if d.final_status == "pending" and d.final_check == "person" and d.final_approval_id:
            a = db.get(ApprovalRequest, d.final_approval_id)
            if a is not None and a.status in ("approved", "rejected", "expired"):
                result = "approved" if a.status == "approved" else "rejected"
                res = db.execute(update(Decomp).where(Decomp.id == d.id, Decomp.final_status == "pending")
                                 .values(final_status=result, final_checked_by=a.resolved_by, final_checked_at=_now())
                                 .execution_options(synchronize_session=False))
                if res.rowcount == 1:
                    d.final_status, d.final_checked_by = result, a.resolved_by
                    _rec(db, None, d, f"task.final_check.{result}", target=("task", d.parent_task_id), reason=a.note,
                         diff={"final_status": ["pending", result], "checked_by": [None, a.resolved_by]})
                    if result == "approved":
                        ready_notice(db, d, notices)   # U9 B-8
                    moved = True
    return moved


def sync_workspace(db: Session, workspace, now=None) -> list:
    """reminders/run hook: sync live plans; remind verifiers of submissions left unverified."""
    from app.oadev.stall import interval, max_reminders, stall_hours
    from datetime import timedelta, timezone
    report = []
    plans = db.execute(select(Decomp).where(Decomp.workspace_id == workspace.id, Decomp.status.in_(LIVE))).scalars().all()
    for d in plans:
        notices = _Notices()
        try:
            if sync_plan(db, None, d, notices):
                report.append({"kind": "decomposition", "decomposition_id": d.id, "step": "synced", "status": d.status})
            db.commit()
        except IntegrityError:
            db.rollback()
            notices.clear()
        notices.flush()
    now = now or _now()
    wait = timedelta(hours=stall_hours()["requested"])
    for d in [p for p in plans if p.status == "confirmed"]:
        for item in latest_items(db, d):
            if item.status != "submitted" or (item.remind_count or 0) >= max_reminders():
                continue
            since = item.last_reminded_at or item.updated_at
            if since is not None and since.tzinfo is None:
                since = since.replace(tzinfo=timezone.utc)
            if since is None or now - since < (interval() if item.last_reminded_at else wait):
                continue
            res = db.execute(update(Item).where(Item.id == item.id, Item.remind_count == (item.remind_count or 0))
                             .values(remind_count=(item.remind_count or 0) + 1, last_reminded_at=now)
                             .execution_options(synchronize_session=False))
            if res.rowcount != 1:
                db.rollback()
                continue
            parent = db.get(ProjectTask, d.parent_task_id)
            project = db.get(Project, d.project_id)
            pm = db.get(ProjectMember, parent.member_id) if parent and parent.member_id else None
            _rec(db, None, d, "task.verify.reminded", target=("task", item.task_id),
                 diff={"remind_count": [item.remind_count or 0, (item.remind_count or 0) + 1]})
            db.commit()
            if pm is not None:
                t = db.get(ProjectTask, item.task_id)
                ws = db.get(Workspace, d.workspace_id)
                deliver(db, ws, project, [pm],
                        f"分解した項目「{item.item_key}」（タスク「{t.title if t else '?'}」）が提出されたまま検証されていません。"
                        f"受理するか、理由を付けて差し戻してください（POST /v1/projects/{project.id}/tasks/{item.task_id}/verify）。",
                        title=f"{project.name}: 検証待ち", meta={"kind": "verify_reminder", "task_id": item.task_id,
                                                                 "project_id": project.id},
                        channel_id=parent.channel_id if parent else None)
            report.append({"kind": "decomposition", "decomposition_id": d.id, "step": "verify_reminder",
                           "task_id": item.task_id})
    return report


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _item_out(db, i: Item) -> dict:
    t = db.get(ProjectTask, i.task_id) if i.task_id else None
    vs = db.execute(select(Verification).where(Verification.item_id == i.id).order_by(Verification.verified_at)
                    ).scalars().all()
    return {
        "id": i.id, "key": i.item_key, "attempt": i.attempt, "status": i.status, "title": i.title,
        "requirement": i.requirement, "phase": i.phase, "assignee": i.assignee_label, "performer_label": i.performer_label,
        "input_doc": {"id": i.input_doc_id, "version": i.input_doc_version} if i.input_doc_id else None,
        "retry_of_item_id": i.retry_of_item_id,
        "after": list(i.after_keys or []), "waiting_on": open_predecessors(db, i), "stage": item_stage(db, i),
        "task": {"id": t.id, "status": t.status, "title": t.title} if t else None,
        "verifications": [{"result": v.result, "verifier": v.verifier, "note": v.note, "performer_label": v.performer_label,
                           "deliverable_doc": {"id": v.deliverable_doc_id, "version": v.deliverable_doc_version}
                           if v.deliverable_doc_id else None, "verified_at": wi.iso(v.verified_at)} for v in vs],
    }


def _plan_out(db, d: Decomp) -> dict:
    rows = db.execute(select(Item).where(Item.decomposition_id == d.id)
                      .order_by(Item.position, Item.item_key, Item.attempt)).scalars().all()
    latest = latest_items(db, d)
    a = db.get(ApprovalRequest, d.approval_id) if d.approval_id else None
    return {
        "id": d.id, "version": d.version, "status": d.status, "confirmation": d.confirmation,
        "approval": {"id": a.id, "status": a.status, "required_role": a.required_role} if a else None,
        "plan_doc_id": d.plan_doc_id, "note": d.note, "max_returns": d.max_returns,
        "decomposed_by": d.decomposed_by, "confirmed_by": d.confirmed_by, "confirmed_at": wi.iso(d.confirmed_at),
        "created_at": wi.iso(d.created_at),
        "items": [_item_out(db, i) for i in latest],
        "attempts": [_item_out(db, i) for i in rows],
        "settled": d.status == "confirmed" and bool(latest) and all(i.status in SETTLED for i in latest),
        "final_check": {"level": d.final_check, "status": d.final_status, "approval_id": d.final_approval_id,
                        "checked_by": d.final_checked_by, "checked_at": wi.iso(d.final_checked_at)},
        "requirements": [{"requirement": i.requirement, "item": i.item_key, "status": i.status} for i in latest],
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def _may_decompose(db, ctx, project, parent) -> bool:
    member = db.get(ProjectMember, parent.member_id) if parent.member_id else None
    return wi.can_manage(db, ctx, project) or wi.caller_is(db, ctx, member)


@router.post("/projects/{project_id}/tasks/{task_id}/decompose")
def decompose(project_id: str, task_id: str, body: DecomposeBody, db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    parent = _task(db, project, task_id)
    if parent is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    return create_plan(db, ctx, project, parent, body)


def create_plan(db: Session, ctx, project: Project, parent: ProjectTask, body: DecomposeBody):
    """The one path that creates a plan (prototype 10 ④): both POST .../decompose and
    .../decompose/from-template come through here, so the depth and size limits, the
    Q2 confirmation raise and the §10 final-check rule always apply."""
    if not _may_decompose(db, ctx, project, parent):
        return json_response(ResponseCode.FORBIDDEN, "Only the task's assignee, a project owner, an admin or bit can decompose it")
    if parent.status not in ("accepted", "in_progress"):
        return json_response(ResponseCode.CONFLICT, "Accept the task before decomposing it")
    if depth_of(db, parent.id) >= MAX_DEPTH:
        return json_response(ResponseCode.CONFLICT, f"Decomposition is limited to {MAX_DEPTH} levels")
    if not body.items or len(body.items) > MAX_ITEMS:
        return json_response(ResponseCode.BAD_REQUEST, f"items: 1 to {MAX_ITEMS}")
    mr = body.max_returns if body.max_returns is not None else 3
    if not (0 <= mr <= MAX_RETURNS):
        return json_response(ResponseCode.BAD_REQUEST, f"max_returns: 0 to {MAX_RETURNS}")
    previous = live_plan(db, parent.id)
    if previous is not None and not body.supersede:
        return json_response(ResponseCode.CONFLICT, "This task already has a plan; send supersede=true with adopt / cancel")

    from app.oadev.docs import _find_doc
    specs, seen = [], set()
    for pos, s in enumerate(body.items):
        if not _KEY.match(s.key or "") or s.key in seen:
            return json_response(ResponseCode.BAD_REQUEST, "item keys: unique, lowercase letters, digits, '_' or '-'")
        seen.add(s.key)
        title = (s.title or "").strip()[:200]
        if not title:
            return json_response(ResponseCode.BAD_REQUEST, "every item needs a title")
        if s.phase and s.phase not in PHASES:
            return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
        member = wi.member_in_project(db, project, s.member_id)
        if member is None:
            return json_response(ResponseCode.BAD_REQUEST, f"item {s.key}: member_id must be a member of this project")
        doc = None
        if s.input_doc:
            doc = _find_doc(db, ctx, s.input_doc)
            if doc is None:
                return json_response(ResponseCode.BAD_REQUEST, f"item {s.key}: unknown input_doc")
            if s.input_doc_version is not None and not (1 <= s.input_doc_version <= doc.current_version):
                return json_response(ResponseCode.BAD_REQUEST, f"item {s.key}: input_doc_version out of range")
        specs.append((pos, s, title, member, doc))
    problem = check_after({s.key: list(s.after or []) for _, s, _, _, _ in specs})
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    plan_doc = _find_doc(db, ctx, body.plan_doc) if body.plan_doc else None
    if body.plan_doc and plan_doc is None:
        return json_response(ResponseCode.BAD_REQUEST, "unknown plan_doc")

    # supersede: every unfinished item of the previous plan is adopted or cancelled, explicitly
    adopt, cancel = set(body.adopt or []), set(body.cancel or [])
    carried = {}
    if previous is not None:
        for it in latest_items(db, previous):
            if it.item_key in adopt:          # U9 B-6: settled items may be carried too (adding items to a plan)
                carried[it.item_key] = it
                continue
            if it.status in SETTLED or it.status == "returned":
                continue
            if it.item_key not in cancel:
                return json_response(ResponseCode.CONFLICT,
                                     f"item {it.item_key} of the previous plan is unfinished: list it in adopt or cancel")
        if set(carried) - seen:
            return json_response(ResponseCode.BAD_REQUEST, "an adopted item must also appear in the new items (same key)")

    # confirmation level (Q2): a non-proxy agent delegating to anyone but itself needs at least "agent"
    level = body.confirmation or "none"
    if level not in ("none", "agent", "person"):
        return json_response(ResponseCode.BAD_REQUEST, "confirmation must be none, agent or person")
    raised = False
    if ctx.viewer.is_agent and ctx.viewer.agent_name not in wi.proxy_agents() and level == "none":
        if any(not wi.caller_is(db, ctx, m) for _, _, _, m, _ in specs):
            level, raised = "agent", True

    final, problem = final_check_for(ctx, db, project, parent, body.final_check, level)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST if "must be" in problem or "asked for" in problem
                             else ResponseCode.FORBIDDEN, problem)
    version = (db.execute(select(func.max(Decomp.version)).where(Decomp.parent_task_id == parent.id)).scalar() or 0) + 1
    d = Decomp(workspace_id=ctx.workspace.id, project_id=project.id, parent_task_id=parent.id, version=version,
               status="pending_confirmation", confirmation=level, plan_doc_id=plan_doc.id if plan_doc else None,
               note=wi.clean_note(body.note), max_returns=mr, decomposed_by=ctx.viewer.label, final_check=final)
    db.add(d)
    db.flush()
    if previous is not None:
        previous.status = "superseded"
        for it in latest_items(db, previous):
            if it.item_key in cancel and it.status not in SETTLED:
                it.status = "cancelled"
        _rec(db, ctx, previous, "task.decompose.supersede", target=("decomposition", previous.id),
             diff={"status": ["confirmed", "superseded"], "by_version": [None, version],
                   "adopted": [None, sorted(carried)], "cancelled": [None, sorted(cancel)]})
    for pos, s, title, member, doc in specs:
        old = carried.get(s.key)
        item = Item(decomposition_id=d.id, item_key=s.key, position=pos, title=title,
                    requirement=wi.clean_note(s.requirement), phase=s.phase, note=wi.clean_note(s.note),
                    assignee_member_id=member.id, assignee_label=_label_for(db, member),
                    performer_label=(s.performer_label or "").strip()[:120] or None,
                    input_doc_id=doc.id if doc else None,
                    input_doc_version=s.input_doc_version if doc else None,
                    after_keys=list(dict.fromkeys(s.after)) if s.after else None,
                    attempt=1, status="planned")
        if old is not None:  # carried over: keep its task and state
            item.task_id, item.status, item.attempt = old.task_id, old.status, old.attempt
            item.retry_of_item_id = old.retry_of_item_id
        db.add(item)
    db.flush()
    _rec(db, ctx, d, "task.decompose.create", target=("decomposition", d.id),
         diff=audit.created({"parent_task_id": parent.id, "version": version, "confirmation": level,
                             "final_check": final,
                             "items": [s.key for _, s, _, _, _ in specs],
                             "requirements": [s.requirement for _, s, _, _, _ in specs if s.requirement] or None}),
         reason="confirmation raised to agent (delegating to others)" if raised else None)
    notices = _Notices()
    if level == "none":
        _confirm(db, ctx, d, ctx.viewer.label, notices, note="no confirmation required")
    elif level == "person":
        ch = resolve_channel(db, project, parent.channel_id)
        step = {"key": f"decomp-{version}", "title": f"「{parent.title}」の分解計画（第{version}版）",
                "approval_floor": "any",
                "note": "\n".join(f"- {s.key}: {title}（{wi.member_label(m, None) or ''}）"
                                  + (f" ← {s.requirement}" if s.requirement else "") for _, s, title, m, _ in specs)}
        a = gates.open_gate(db, db.get(Workspace, project.workspace_id), project, ch,
                            run_name=f"分解 {parent.title}", step=step, run_id=d.id,
                            requested_by=ctx.viewer.agent_name if ctx.viewer.is_agent else None)
        d.approval_id = a.id
        if a.status == "rejected":  # a policy blocks it
            d.status = "rejected"
    db.commit()
    notices.flush()
    db.refresh(d)
    return success_response({"decomposition": _plan_out(db, d), "confirmation_raised": raised})


@router.get("/projects/{project_id}/tasks/{task_id}/decomposition")
def get_decomposition(project_id: str, task_id: str, network: str = Query(...), db: Session = Depends(get_db),
                      x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    parent = _task(db, project, task_id)
    if parent is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    plans = db.execute(select(Decomp).where(Decomp.parent_task_id == parent.id).order_by(Decomp.version)).scalars().all()
    notices = _Notices()
    for d in plans:
        if d.status in LIVE:
            sync_plan(db, ctx, d, notices)
    db.commit()
    notices.flush()
    current = live_plan(db, parent.id)
    it = item_of_task(db, parent.id)
    return success_response({
        "parent": {"id": parent.id, "title": parent.title, "note": parent.note, "status": parent.status,
                   "assignee": parent.assignee_label, "depth": depth_of(db, parent.id),
                   "sub_task_of": db.get(Decomp, it.decomposition_id).parent_task_id if it else None},
        "current": _plan_out(db, current) if current else None,
        "history": [{"id": d.id, "version": d.version, "status": d.status} for d in plans],
        "can_complete": blockers(db, parent) is None,
    })


def _load_plan(db, network, token, authorization, did):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, None, err
    d = db.get(Decomp, did) if _is_uuid(did) else None
    if d is None or str(d.workspace_id) != ctx.wid:
        return None, None, None, json_response(ResponseCode.NOT_FOUND, "Decomposition not found")
    return ctx, d, db.get(Project, d.project_id), None


def _may_confirm(db, ctx, project, d: Decomp) -> bool:
    """agent-level: the parent's requester or an owner-action holder — never the decomposer itself."""
    if ctx.viewer.label == d.decomposed_by and not wi.can_manage(db, ctx, project):
        return False
    parent = db.get(ProjectTask, d.parent_task_id)
    return wi.can_manage(db, ctx, project) or (parent is not None and parent.requested_by == ctx.viewer.label)


@router.post("/oadev/decompositions/{did}/confirm")
def confirm_plan(did: str, body: ConfirmBody, db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, d, project, err = _load_plan(db, body.network, x_workspace_token, authorization, did)
    if err:
        return err
    if d.confirmation == "person":
        return json_response(ResponseCode.CONFLICT, "This plan is confirmed by a person in Approvals")
    if not _may_confirm(db, ctx, project, d):
        return json_response(ResponseCode.FORBIDDEN, "The parent task's requester or an owner confirms this plan (not its author)")
    notices = _Notices()
    if not _confirm(db, ctx, d, ctx.viewer.label, notices, note=wi.clean_note(body.note)):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"The plan is {d.status}")
    db.commit()
    notices.flush()
    db.refresh(d)
    return success_response({"decomposition": _plan_out(db, d)})


@router.post("/oadev/decompositions/{did}/reject")
def reject_plan(did: str, body: ConfirmBody, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, d, project, err = _load_plan(db, body.network, x_workspace_token, authorization, did)
    if err:
        return err
    if d.confirmation == "person":
        return json_response(ResponseCode.CONFLICT, "This plan is decided by a person in Approvals")
    if not _may_confirm(db, ctx, project, d):
        return json_response(ResponseCode.FORBIDDEN, "The parent task's requester or an owner decides this plan (not its author)")
    reason = wi.clean_note(body.reason)
    if not reason:
        return json_response(ResponseCode.BAD_REQUEST, "reason is required")
    res = db.execute(update(Decomp).where(Decomp.id == d.id, Decomp.status == "pending_confirmation")
                     .values(status="rejected").execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"The plan is {d.status}")
    _rec(db, ctx, d, "task.decompose.reject", target=("decomposition", d.id), reason=reason,
         diff={"status": ["pending_confirmation", "rejected"]})
    db.commit()
    db.refresh(d)
    return success_response({"decomposition": _plan_out(db, d)})


@router.post("/projects/{project_id}/tasks/{task_id}/verify")
def verify(project_id: str, task_id: str, body: VerifyBody, db: Session = Depends(get_db),
           x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Verify a submitted sub-task (task_id is the sub-task)."""
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    t = _task(db, project, task_id)
    item = item_of_task(db, task_id) if t is not None else None
    if item is None:
        return json_response(ResponseCode.NOT_FOUND, "Not a sub-task of a decomposition")
    d = db.get(Decomp, item.decomposition_id)
    if d.status != "confirmed":
        return json_response(ResponseCode.CONFLICT, f"The plan is {d.status}")
    parent = db.get(ProjectTask, d.parent_task_id)
    pm = db.get(ProjectMember, parent.member_id) if parent and parent.member_id else None
    cm = db.get(ProjectMember, t.member_id) if t.member_id else None
    if cm is not None and wi.caller_is(db, ctx, cm):
        return json_response(ResponseCode.FORBIDDEN, "The sub-task's own assignee cannot verify it")
    if not (wi.caller_is(db, ctx, pm) or wi.can_manage(db, ctx, project)):
        return json_response(ResponseCode.FORBIDDEN, "The parent task's assignee (or an owner) verifies sub-tasks")
    if body.result not in ("accepted", "returned"):
        return json_response(ResponseCode.BAD_REQUEST, "result must be accepted or returned")
    note = wi.clean_note(body.note)
    if body.result == "returned" and not note:
        return json_response(ResponseCode.BAD_REQUEST, "a return needs a note (what to fix)")
    notices = _Notices()
    sync_plan(db, ctx, d, notices)
    item = item_of_task(db, task_id)
    if item.status != "submitted":
        db.commit()
        return json_response(ResponseCode.CONFLICT, f"Only a submitted sub-task can be verified (it is {item.status})")
    doc = None
    if body.deliverable_doc:
        from app.oadev.docs import _find_doc
        doc = _find_doc(db, ctx, body.deliverable_doc)
        if doc is None:
            return json_response(ResponseCode.BAD_REQUEST, "unknown deliverable_doc")
        if body.deliverable_doc_version is not None and not (1 <= body.deliverable_doc_version <= doc.current_version):
            return json_response(ResponseCode.BAD_REQUEST, "deliverable_doc_version out of range")
    res = db.execute(update(Item).where(Item.id == item.id, Item.status == "submitted")
                     .values(status=body.result, updated_at=_now()).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The sub-task changed meanwhile; reload and retry")
    item.status = body.result
    performer = (body.performer_label or "").strip()[:120] or item.performer_label
    db.add(Verification(item_id=item.id, task_id=t.id, attempt=item.attempt, verifier=ctx.viewer.label,
                        result=body.result, note=note, performer_label=performer,
                        deliverable_doc_id=doc.id if doc else None,
                        deliverable_doc_version=(body.deliverable_doc_version or (doc.current_version if doc else None))))
    if doc is not None:
        _doc_ref(db, d.workspace_id, t.id, doc.id, body.deliverable_doc_version or doc.current_version,
                 "deliverable", ctx.viewer.label)
    _rec(db, ctx, d, f"task.verify.{body.result}", target=("task", t.id), reason=note,
         diff={"item_status": ["submitted", body.result], "item_key": [None, item.item_key],
               "attempt": [None, item.attempt]})
    if body.result == "returned":
        if item.attempt - 1 >= d.max_returns:
            _rec(db, ctx, d, "task.verify.returns_exhausted", target=("task", t.id),
                 reason=f"max_returns {d.max_returns}")
            owners = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                            ProjectMember.role == "owner")).scalars().all()
            ws = db.get(Workspace, project.workspace_id)
            targets = list(owners) + ([pm] if pm is not None and pm not in owners else [])
            notices.append(lambda: deliver(db, ws, project, targets,
                                           f"項目「{item.item_key}」は差し戻しの上限（{d.max_returns} 回）に達しました。"
                                           f"計画を見直すか（supersede）、親タスクを理由付きで close してください。",
                                           title=f"{project.name}: 差し戻しの上限", meta={"kind": "verify_exhausted",
                                                                                           "task_id": t.id}))
        else:
            nxt = Item(decomposition_id=d.id, item_key=item.item_key, position=item.position, title=item.title,
                       requirement=item.requirement, phase=item.phase,
                       note=wi.clean_note(f"差し戻し（{item.attempt} 回目）: {note}" + (f"\n{item.note}" if item.note else "")),
                       assignee_member_id=item.assignee_member_id, assignee_label=item.assignee_label,
                       performer_label=item.performer_label, input_doc_id=item.input_doc_id,
                       input_doc_version=item.input_doc_version, attempt=item.attempt + 1, retry_of_item_id=item.id,
                       status="planned")
            db.add(nxt)
            db.flush()
            _materialize(db, None, d, nxt, notices)
    _settled_notice(db, d, notices)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The sub-task changed meanwhile; reload and retry")
    notices.flush()
    db.refresh(d)
    return success_response({"decomposition": _plan_out(db, d)})


@router.get("/projects/{project_id}/tasks/{task_id}/verifications")
def list_verifications(project_id: str, task_id: str, network: str = Query(...), db: Session = Depends(get_db),
                       x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    item = item_of_task(db, task_id) if _task(db, project, task_id) is not None else None
    if item is None:
        return json_response(ResponseCode.NOT_FOUND, "Not a sub-task of a decomposition")
    keyed = db.execute(select(Item).where(Item.decomposition_id == item.decomposition_id,
                                          Item.item_key == item.item_key).order_by(Item.attempt)).scalars().all()
    return success_response({"item_key": item.item_key, "attempts": [_item_out(db, i) for i in keyed]})


@router.post("/oadev/decompositions/{did}/final-check")
def final_check(did: str, body: FinalCheckBody, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Agent-level final check of the parent's result (person level is decided in Approvals)."""
    ctx, d, project, err = _load_plan(db, body.network, x_workspace_token, authorization, did)
    if err:
        return err
    if d.final_check == "person":
        return json_response(ResponseCode.CONFLICT, "This final check is decided by a person in Approvals")
    if d.final_check == "none" or d.final_status != "pending":
        return json_response(ResponseCode.CONFLICT, f"No final check is waiting (status {d.final_status})")
    parent = db.get(ProjectTask, d.parent_task_id)
    pm = db.get(ProjectMember, parent.member_id) if parent.member_id else None
    if wi.caller_is(db, ctx, pm):
        return json_response(ResponseCode.FORBIDDEN, "The parent's own assignee cannot do its final check")
    if not (wi.can_manage(db, ctx, project) or parent.requested_by == ctx.viewer.label):
        return json_response(ResponseCode.FORBIDDEN, "The parent task's requester or an owner does the final check")
    if body.result not in ("approved", "rejected"):
        return json_response(ResponseCode.BAD_REQUEST, "result must be approved or rejected")
    note = wi.clean_note(body.note)
    if body.result == "rejected" and not note:
        return json_response(ResponseCode.BAD_REQUEST, "a rejection needs a note")
    res = db.execute(update(Decomp).where(Decomp.id == d.id, Decomp.final_status == "pending")
                     .values(final_status=body.result, final_checked_by=ctx.viewer.label, final_checked_at=_now())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The final check changed meanwhile; reload")
    _rec(db, ctx, d, f"task.final_check.{body.result}", target=("task", parent.id), reason=note,
         diff={"final_status": ["pending", body.result], "checked_by": [None, ctx.viewer.label]})
    notices = _Notices()
    if body.result == "approved":
        ready_notice(db, d, notices)   # U9 B-8
    db.commit()
    notices.flush()
    db.refresh(d)
    return success_response({"decomposition": _plan_out(db, d)})


@router.post("/projects/{project_id}/tasks/{task_id}/close")
def close_task(project_id: str, task_id: str, body: CloseBody, db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Owner action: complete a decomposed parent despite unsettled items (they are cancelled)."""
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    parent = _task(db, project, task_id)
    if parent is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    reason = wi.clean_note(body.reason)
    if not reason:
        return json_response(ResponseCode.BAD_REQUEST, "reason is required")
    d = live_plan(db, parent.id)
    if d is None:
        return json_response(ResponseCode.CONFLICT, "This task has no live plan; complete it normally")
    if d.final_check == "person" and not wi.is_person(ctx):
        return json_response(ResponseCode.FORBIDDEN, "A task that needs a person's final check is closed by a signed-in person")
    pm = db.get(ProjectMember, parent.member_id) if parent.member_id else None
    if d.final_check != "none" and wi.caller_is(db, ctx, pm):
        # U8: closing completes the parent without its final check; its own assignee may not do that
        return json_response(ResponseCode.FORBIDDEN, "The parent's own assignee cannot close it past its final check")
    cancelled = []
    for it in latest_items(db, d):
        if it.status not in SETTLED:
            it.status = "cancelled"
            cancelled.append(it.item_key)
    if d.status == "pending_confirmation":
        d.status = "rejected"
    if not wi.transition(db, parent, UNFINISHED, "done", {"completed_at": _now()}):
        db.rollback()
        return json_response(ResponseCode.CONFLICT, f"The task is {parent.status}")
    from app.oadev.envs import auto_release_for_task  # prototype 10, Q3
    auto_release_for_task(db, parent.id, "task closed")
    from app.oadev.taskchannels import set_archived  # prototype 13 §3
    set_archived(db, parent.id, True)
    _rec(db, ctx, d, "task.close", target=("task", parent.id), reason=reason,
         diff={"status": [parent.status, "done"], "cancelled_items": [None, cancelled]})
    db.commit()
    db.refresh(parent)
    return success_response({"task": {"id": parent.id, "status": parent.status}, "cancelled_items": cancelled})


def _route_order() -> None:
    """Keep POST .../tasks/{task_id}/{action} (prototype 4) after this module's
    fixed paths, which it would otherwise match first."""
    generic = [r for r in router.routes if getattr(r, "path", "") == "/v1/projects/{project_id}/tasks/{task_id}/{action}"]
    for r in generic:
        router.routes.remove(r)
        router.routes.append(r)


_route_order()
