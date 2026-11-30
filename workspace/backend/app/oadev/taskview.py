"""One task, with what the caller can do next (OAdev fork, prototype 13 §5).

    GET /v1/projects/{pid}/tasks/{tid}?network=

Returns the task, its parent and children (decomposition, prototype 9), the
sub-task item it is (if any), the workflow gate on its step (prototype 7),
its own channel (§3), and:

    actions: [{name, method, path, needs}]   what this caller can do now (would get 200)
    blocked: [{name, reason_code}]            what the current state calls for but this caller cannot do
    next:    {actor, action, waiting_since}   whose turn it is

Built from the same predicates the write routes use (workitems.caller_is /
can_manage, decomposition.blockers / _may_decompose / _may_confirm, upstream
approvals.can_resolve), so the list cannot drift from what the routes accept.
Reason codes are stable identifiers; the UI holds the Japanese text.
"""

from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalRequest
from app.oadev import decomposition as dec
from app.oadev import workitems as wi
from app.oadev.models import (
    OadevDecompositionItem as Item, OadevWorkflowStep as WfStep, Project, ProjectMember, ProjectTask,
)
from app.oadev.projects_router import _load_project, router
from app.response import ResponseCode, json_response, success_response

UNFINISHED = ("requested", "accepted", "in_progress")


def _code(why: str) -> str:
    w = (why or "").lower()
    if "not confirmed" in w:
        return "plan_unconfirmed"
    if "not settled" in w:
        return "children_unsettled"
    if "returned this task" in w:
        return "final_check_rejected"
    if "final check" in w:
        return "final_check_pending"
    return "blocked"


def _approval_allows(db, ctx, approval_id: Optional[str]) -> Optional[bool]:
    """None: no pending approval; True/False: the caller may / may not decide it (people only, prototype 7)."""
    a = db.get(ApprovalRequest, approval_id) if approval_id else None
    if a is None or a.status != "pending":
        return None
    if not wi.is_person(ctx):
        return False
    from app.services import approvals as svc
    return bool(svc.can_resolve(a, ctx.viewer.email, ctx.role))


# Kie 2026-12-01: when it is someone's turn to check this task, say what is to be checked and show it, where the
# card opens — before, only the main button said so ("承認する"), and nobody could tell what was being approved
REVIEW_ACTIONS = {"approve_gate": "gate", "approve_plan": "plan", "confirm_plan": "plan", "approve_final": "final",
                  "final_check": "final", "verify": "verify", "accept": "accept"}


def _latest_report(db: Session, t: ProjectTask, channel_name: Optional[str]) -> Optional[dict]:
    """The work's latest account in the task's channel: the completion report (U23), else the assignee's last post."""
    if not channel_name:
        return None
    from app.models import EventRecord
    rows = db.execute(select(EventRecord).where(EventRecord.target == f"channel/{channel_name}",
                                                EventRecord.type.like("workspace.message.posted%"))
                      .order_by(EventRecord.timestamp.desc()).limit(50)).scalars().all()
    agent = None
    if t.member_id:
        m = db.get(ProjectMember, t.member_id)
        agent = m.agent_name if m is not None and m.member_kind == "agent" else None
    fallback = None
    for e in rows:
        meta = (e.metadata_ or {}).get("oadev") or {}
        payload = e.payload or {}
        text = (payload.get("content") or "").strip()
        if not text or payload.get("message_type") == "approval" or payload.get("approval") or meta.get("kind"):
            if not (meta.get("kind") == "task.report" and text):
                continue   # approval requests / results and the fork's own notices are not the work's account
        if meta.get("kind") == "task.report" and meta.get("task_id") == t.id:
            return {"text": text[:1200], "by": e.source, "at": e.timestamp, "event_id": e.id, "report": True}
        if fallback is None and agent and e.source in (f"openagents:{agent}", agent):
            fallback = {"text": text[:1200], "by": e.source, "at": e.timestamp, "event_id": e.id, "report": False}
    return fallback


def _review(db: Session, project: Project, t: ProjectTask, ev: dict, d, channel_name: Optional[str]) -> Optional[dict]:
    """What the current turn asks someone to check, and the things to look at. None when the turn is not a check."""
    nxt = ev.get("next") or {}
    kind = REVIEW_ACTIONS.get(nxt.get("action") or "")
    if kind is None:
        return None
    who = t.assignee_label or None
    out = {"kind": kind, "action": nxt.get("action"), "actor": nxt.get("actor"), "work_by": who,
           "mine": any(a["name"] == nxt.get("action") for a in ev.get("actions", []))}
    if kind == "gate" and ev.get("gate"):
        from app.oadev.models import OadevWorkflowRun
        g = ev["gate"]
        run = db.get(OadevWorkflowRun, g["run_id"])
        name = (run.snapshot or {}).get("name") if run else None
        out.update(run={"id": g["run_id"], "name": name, "step": g["step_key"]}, approval_id=g["approval_id"],
                   what=f"ワークフロー「{name or '—'}」のステップ「{g['step_key']}」の承認")
    elif kind in ("plan", "final") and d is not None:
        out.update(plan={"id": d.id, "version": d.version, "proposed_by": d.decomposed_by},
                   approval_id=d.approval_id if kind == "plan" else d.final_approval_id,
                   what=f"計画 v{d.version} の承認" if kind == "plan" else "最終確認（子タスクがすべて終わったこの仕事を締めてよいか）")
    elif kind == "verify":
        out["what"] = "子タスクの成果の検証"
    elif kind == "accept":
        out["what"] = "依頼の受諾"
    if kind in ("gate", "verify", "final"):
        out["report"] = _latest_report(db, t, channel_name)
    return out


def _channel_name_of(db: Session, channel_id) -> Optional[str]:
    if not channel_id:
        return None
    from app.models import Channel
    ch = db.get(Channel, channel_id)
    return ch.name if ch is not None else None


def _attempts(db: Session, t: ProjectTask, item) -> Optional[dict]:
    """N3 (§6.2): a returned item's attempts point at each other — the next attempt shows the previous one and
    why it was returned; the returned one shows that it was returned and links the next."""
    from app.oadev.models import OadevTaskVerification as Ver
    prev = nxt = None
    if item is not None and (item.attempt or 1) > 1:
        same = select(Item.id).where(Item.decomposition_id == item.decomposition_id, Item.item_key == item.item_key)
        v = db.execute(select(Ver).where(Ver.item_id.in_(same), Ver.attempt == item.attempt - 1,
                                         Ver.result == "returned")).scalars().first()
        if v is not None:
            prev = {"task_id": v.task_id, "attempt": v.attempt, "note": v.note}
    v = db.execute(select(Ver).where(Ver.task_id == t.id, Ver.result == "returned")
                   .order_by(Ver.attempt.desc())).scalars().first()
    if v is not None:
        it = db.get(Item, v.item_id)
        if it is not None:      # the item as it is now (a later plan version may carry it as a new row)
            it = db.execute(select(Item).where(Item.decomposition_id == it.decomposition_id, Item.item_key == it.item_key)
                            .order_by(Item.attempt.desc(), Item.created_at.desc()).limit(1)).scalar_one_or_none() or it
        if it is not None and it.task_id and it.task_id != t.id:
            nxt = {"task_id": it.task_id, "attempt": it.attempt, "note": v.note}
    return {"previous": prev, "next": nxt} if prev or nxt else None


def _other_people(db: Session, project: Project, ctx) -> bool:
    """Is there a person in the project besides the viewer (someone who could approve the viewer's plan)?"""
    from app.models import User
    mine = (ctx.viewer.email or "").strip().lower()
    emails = db.execute(select(User.email).join(ProjectMember, ProjectMember.user_id == User.id).where(
        ProjectMember.project_id == project.id, ProjectMember.member_kind == "human")).scalars().all()
    return any(e and e.strip().lower() != mine for e in emails)


def evaluate(db: Session, ctx, project: Project, t: ProjectTask) -> dict:
    member = db.get(ProjectMember, t.member_id) if t.member_id else None
    mine = wi.caller_is(db, ctx, member)
    manage = wi.can_manage(db, ctx, project)
    base = f"/v1/projects/{project.id}/tasks/{t.id}"
    actions, blocked = [], []

    def can(name, method, path, needs=()):
        actions.append({"name": name, "method": method, "path": path, "needs": list(needs)})

    def cannot(name, code):
        blocked.append({"name": name, "reason_code": code})

    # the task's own transitions (prototype 4)
    for name, (src, _) in wi.ASSIGNEE_ACTIONS.items():
        if t.status not in src:
            continue
        if not mine and name == "complete" and dec.requester_may_complete(db, ctx, t):
            can(name, "POST", f"{base}/{name}")            # U9 B-8: the requester closes out a checked parent
        elif not mine:
            cannot(name, "not_assignee" if member is not None else "no_assignee")
        elif name == "start" and dec.waiting_on(db, t.id):
            cannot(name, "predecessor_open")                # U9 B-6: held until the predecessors settle
        elif name == "complete" and dec.blockers(db, t):
            cannot(name, _code(dec.blockers(db, t)))
        else:
            can(name, "POST", f"{base}/{name}", ["reason?"] if name == "decline" else ())
    for name, (src, _) in wi.OWNER_ACTIONS.items():
        if t.status not in src or (name == "rerequest" and member is None):
            continue
        can(name, "POST", f"{base}/{name}") if manage else cannot(name, "owner_only")
    if t.status != "done":
        can("reassign", "PATCH", base, ["member_id"]) if manage else None
    if wi.may_take(db, ctx, project, t, member):   # U23 case A: an owner / admin takes it over
        can("take", "POST", f"{base}/take")

    # decomposition (prototype 9)
    d = dec.live_plan(db, t.id)
    if d is None and t.status in ("accepted", "in_progress") and dec.depth_of(db, t.id) < dec.MAX_DEPTH \
            and dec._may_decompose(db, ctx, project, t):
        can("decompose", "POST", f"{base}/decompose", ["items"])
    if d is not None:
        if t.status in UNFINISHED:
            if manage and mine and d.final_check != "none":
                cannot("close", "self_final_check")      # U8: closing would skip the final check of one's own work
            elif manage and not (d.final_check == "person" and not wi.is_person(ctx)):
                can("close", "POST", f"{base}/close", ["reason"])
            elif manage:
                cannot("close", "person_only")
        if d.status == "pending_confirmation":
            if d.confirmation == "person":
                ok = _approval_allows(db, ctx, d.approval_id)
                if ok is not None and (d.decomposed_by or "") == ctx.viewer.label:
                    # N1: nobody approves their own plan; N2 (§6.3): say so when no other person could
                    cannot("approve_plan", "self_plan" if _other_people(db, project, ctx) else "self_plan_alone")
                elif ok:
                    can("approve_plan", "POST", f"/v1/approvals/{d.approval_id}/approve")
                elif ok is False:
                    cannot("approve_plan", "approver_only")
            elif dec._may_confirm(db, ctx, project, d):
                can("confirm_plan", "POST", f"/v1/oadev/decompositions/{d.id}/confirm")
            else:
                cannot("confirm_plan", "requester_only")
        if d.status == "confirmed" and d.final_check != "none" and d.final_status == "pending":
            if d.final_check == "person":
                ok = _approval_allows(db, ctx, d.final_approval_id)
                if ok is not None and mine:
                    cannot("approve_final", "self_final_check")   # U8: the approvals route refuses it too
                elif ok:
                    can("approve_final", "POST", f"/v1/approvals/{d.final_approval_id}/approve")
                elif ok is False:
                    cannot("approve_final", "person_only")
            elif mine:
                cannot("final_check", "self_final_check")
            elif manage or t.requested_by == ctx.viewer.label:
                can("final_check", "POST", f"/v1/oadev/decompositions/{d.id}/final-check", ["result", "note?"])
            else:
                cannot("final_check", "requester_only")
    if t.status != "done" and d is None and not db.execute(
            select(dec.Decomp.id).where(dec.Decomp.parent_task_id == t.id)).first() and manage:
        can("delete", "DELETE", base)

    # this task as a sub-task (prototype 9)
    item = dec.item_of_task(db, t.id)
    if item is not None and item.status == "submitted":
        pd = db.get(dec.Decomp, item.decomposition_id)
        parent = db.get(ProjectTask, pd.parent_task_id) if pd else None
        pm = db.get(ProjectMember, parent.member_id) if parent and parent.member_id else None
        if pd is not None and pd.status == "confirmed":
            if mine:
                cannot("verify", "self_verification")
            elif wi.caller_is(db, ctx, pm) or manage:
                can("verify", "POST", f"{base}/verify", ["result", "note?"])
            else:
                cannot("verify", "parent_assignee_only")

    # the workflow gate on this task's step (prototype 7)
    step = db.execute(select(WfStep).where(WfStep.task_id == t.id).order_by(WfStep.started_at.desc())).scalars().first()
    gate = None
    if step is not None and step.status == "waiting_approval" and step.approval_id:
        ok = _approval_allows(db, ctx, step.approval_id)
        gate = {"run_id": step.run_id, "step_key": step.step_key, "approval_id": step.approval_id}
        if ok is not None and mine:
            cannot("approve_gate", "self_gate")             # U9: nobody approves the gate of their own step
        elif ok:
            can("approve_gate", "POST", f"/v1/approvals/{step.approval_id}/approve")
            can("reject_gate", "POST", f"/v1/approvals/{step.approval_id}/reject")
        elif ok is False:
            cannot("approve_gate", "approver_only")

    if project.status == "archived":                      # U9 A-1: a closed project is read-only
        blocked = [{"name": a["name"], "reason_code": "project_closed"} for a in actions]
        actions = []
    return {"actions": actions, "blocked": blocked, "next": _next(db, project, t, member, d, item, gate), "gate": gate,
            "plan": d, "item": item}


def _iso(v):
    return v.isoformat() if v else None


def _plan_turn(db, t, d) -> Optional[dict]:
    """Theme 7 (2026-11-30): a judgement the plan waits for comes before the task's own next step, whatever the
    task's status (a plan can be proposed while the task is only accepted). Named as the button that does it."""
    if d is None or t.status not in UNFINISHED:
        return None
    if d.status == "pending_confirmation":
        if d.confirmation == "person":
            return {"actor": "approver", "action": "approve_plan", "waiting_since": _iso(d.created_at)}
        return {"actor": "requester", "action": "confirm_plan", "waiting_since": _iso(d.created_at)}
    if d.status == "confirmed" and d.final_check != "none" and d.final_status == "pending"             and all(i.status in dec.SETTLED for i in dec.latest_items(db, d)):
        if d.final_check == "person":
            return {"actor": "approver", "action": "approve_final",
                    "waiting_since": _iso(d.settled_notified_at or d.confirmed_at)}
        return {"actor": "requester", "action": "final_check", "waiting_since": _iso(d.settled_notified_at or d.confirmed_at)}
    return None


def _next(db, project, t, member, d, item, gate) -> Optional[dict]:
    who = t.assignee_label or None
    # an approver's turn first: the workflow gate on this step, then a plan waiting for approval / a final check
    if gate is not None:
        return {"actor": "approver", "action": "approve_gate", "waiting_since": _iso(t.completed_at)}
    turn = _plan_turn(db, t, d)
    if turn is not None:
        return turn
    if item is not None and item.status == "submitted":
        return {"actor": "parent_assignee", "action": "verify", "waiting_since": _iso(t.completed_at)}
    if t.status == "requested":
        return {"actor": who, "action": "accept", "waiting_since": _iso(t.requested_at)}
    if t.status == "accepted":
        return {"actor": who, "action": "start", "waiting_since": _iso(t.responded_at)}
    if t.status == "declined":
        return {"actor": "owner", "action": "rerequest", "waiting_since": _iso(t.responded_at)}
    if t.status == "in_progress":
        if d is None:
            return {"actor": who, "action": "complete", "waiting_since": _iso(t.started_at)}
        items = dec.latest_items(db, d)   # (a plan waiting for confirmation is _plan_turn's)
        if any(i.status == "submitted" for i in items):
            return {"actor": who, "action": "verify", "waiting_since": _iso(d.confirmed_at)}
        if any(i.status not in dec.SETTLED for i in items):
            return {"actor": "sub_tasks", "action": "work", "waiting_since": _iso(d.confirmed_at)}
        # (a pending final check is _plan_turn's)  U9 B-8: checked — ready to close out (the requester or the assignee presses it; never automatic)
        return {"actor": who, "action": "complete", "ready": True,
                "waiting_since": _iso(d.final_checked_at or d.confirmed_at)}
    return None


@router.get("/projects/{project_id}/tasks/{task_id}")
def get_task(project_id: str, task_id: str, network: str = Query(...), db: Session = Depends(get_db),
             x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    from app.oadev.tasks import _get_task, _one
    t = _get_task(db, project, task_id)
    if t is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    # the same lazy sync the decomposition routes run (person approvals, submitted sub-tasks)
    notices = dec._Notices()
    it = dec.item_of_task(db, t.id)
    for plan in {p.id: p for p in (dec.live_plan(db, t.id), db.get(dec.Decomp, it.decomposition_id) if it else None)
                 if p is not None and p.status in dec.LIVE}.values():
        dec.sync_plan(db, ctx, plan, notices)
    db.commit()
    notices.flush()
    ev = evaluate(db, ctx, project, t)
    task = _one(db, ctx, project, t)["data"]["task"]
    parent = dec.parent_of(db, t.id)
    d, item = ev["plan"], ev["item"]
    children = None
    if d is not None:
        items = dec.latest_items(db, d)
        by = {}
        for i in items:
            by[i.status] = by.get(i.status, 0) + 1
        children = {"decomposition_id": d.id, "version": d.version, "status": d.status, "confirmation": d.confirmation,
                    "final_check": d.final_check, "final_status": d.final_status, "count": len(items), "by_status": by,
                    "items": [{"key": i.item_key, "title": i.title, "status": i.status, "task_id": i.task_id,
                               "assignee": i.assignee_label, "attempt": i.attempt, "after": list(i.after_keys or []),
                               "waiting_on": dec.open_predecessors(db, i)} for i in items]}
    from app.oadev.taskchannels import own_channel
    own = own_channel(db, t.id)
    attempts = _attempts(db, t, item)
    return success_response({
        "task": task,
        "parent": {"id": parent.id, "title": parent.title, "status": parent.status} if parent else None,
        "children": children,
        "item": {"decomposition_id": item.decomposition_id, "key": item.item_key, "status": item.status,
                 "attempt": item.attempt} if item else None,
        "gate": ev["gate"],
        "attempts": attempts,
        "channel": {"id": t.channel_id, "own": own is not None and own.id == t.channel_id,
                    "status": own.status if own is not None else None} if t.channel_id else None,
        "actions": ev["actions"], "blocked": ev["blocked"], "next": ev["next"],
        "review": _review(db, project, t, ev, d, _channel_name_of(db, t.channel_id)),
        # U5: may this caller edit the task's text and planned dates (the same rule as PATCH: an owner or the assignee)
        "can_edit": wi.can_manage(db, ctx, project) or wi.caller_is(db, ctx, db.get(ProjectMember, t.member_id) if t.member_id else None),
    })
