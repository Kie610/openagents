"""The person's inbox and the home summary (OAdev fork, U2; contract: prototype 13 §6, §10).

    GET /v1/oadev/inbox?network=&kind=&project=&cursor=&limit=
    GET /v1/oadev/home/summary?network=&since=&until=&limit=   (until / limit: the home's daily tab)

The inbox lists only what this person can press. Whether they can is decided
by the same predicates the write routes use: the single-task read's
evaluate() (prototype 13 §5) for tasks, upstream approvals.can_resolve for
approvals — nothing is judged a second time here. People only (403 for agents
and bare tokens). Read-only, except the lazy sync of plans that the
single-task read also runs.

Kinds, stable ids and the time a wait is measured from:

    approval      approval:<approval_id>       the request's creation
    final_check   final_check:<decomposition>  when the children settled
    verification  verification:<item_id>       the child's report (completion)
    acceptance    acceptance:<task_id>         the assignment
    stall         stall:<task_id>              the last transition
    mention       mention:<notification_id>    the post

One item per task: a person's judgement wins (approval > final_check >
verification > acceptance > stall); a stalled task carries `stalled: true`
instead of a second row. counts {total, by_kind, by_project} are over the
whole list, before kind / project filters; items are in the fixed order of kinds (U9 A-2: approval, final_check,
verification, acceptance, mention, stall), oldest wait first within a kind, paged
with an opaque cursor.
"""

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalRequest, Channel, Issue, NotificationRecord
from app.oadev import decomposition as dec
from app.oadev import signals as sig
from app.oadev import workitems as wi
from app.oadev.models import Project, ProjectChannel, ProjectMember, ProjectTask, UsageRecord
from app.oadev.projects_router import _load_view, router
from app.response import ResponseCode, json_response, success_response

KINDS = ("approval", "final_check", "verification", "acceptance", "stall", "mention", "notice", "no_approver")
RANK = {k: i for i, k in enumerate(KINDS)}   # a person's judgement first (one row per task)
ORDER = {k: i for i, k in enumerate(("approval", "final_check", "verification", "acceptance", "mention", "stall", "notice",
                                       "no_approver"))}
DEFAULT_LIMIT, MAX_LIMIT = 50, 200
SECTION_ORDER = {"action": 0, "stopped": 1, "info": 2}
OPEN = ("requested", "accepted", "in_progress")


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.isoformat()


def _encode(cur) -> str:
    return base64.urlsafe_b64encode(json.dumps(cur).encode()).decode().rstrip("=")


def _decode(cur: str):
    try:
        return tuple(json.loads(base64.urlsafe_b64decode(cur + "=" * (-len(cur) % 4))))
    except Exception:  # noqa: BLE001
        return None


def _who(t: ProjectTask) -> Optional[str]:
    return t.assignee_label or None


def _task_items(db: Session, ctx, project: Project, t: ProjectTask, plans_synced: set) -> list:
    """What this person can press on one task, as inbox items (before the one-per-task merge)."""
    from app.oadev.taskview import evaluate
    ev = evaluate(db, ctx, project, t)
    names = {a["name"] for a in ev["actions"]}
    acts = ev["actions"]
    ch_name = _channel_name(db, t.channel_id)
    base = {"ref": {"project_id": project.id, "task_id": t.id, "link": f"/projects/{project.id}/tasks/{t.id}",
                    **({"channel": ch_name} if ch_name else {})},
            "summary": {"what": t.title, "where": project.name, "who": _who(t)}, "actions": acts,
            "occurred_at": _iso(t.last_transition_at or t.requested_at)}
    out = []
    d, item, gate = ev["plan"], ev["item"], ev["gate"]
    if gate and {"approve_gate", "reject_gate"} & names:
        out.append({**base, "id": f"approval:{gate['approval_id']}", "kind": "approval",
                    "ref": {**base["ref"], "approval_id": gate["approval_id"]},
                    "waiting_since": _approval_time(db, gate["approval_id"]) or _iso(t.completed_at)})
    if d is not None and "approve_plan" in names:
        out.append({**base, "id": f"approval:{d.approval_id}", "kind": "approval",
                    "ref": {**base["ref"], "approval_id": d.approval_id}, "waiting_since": _iso(d.created_at)})
    if d is not None and {"name": "approve_plan", "reason_code": "self_plan_alone"} in ev.get("blocked", []):
        # N3 (§6.3): the proposer is the only person who could approve — say so where they look (stopped, blue)
        out.append({**base, "id": f"no_approver:{d.id}", "kind": "no_approver", "actions": [],
                    "ref": {**base["ref"], "approval_id": d.approval_id},
                    "summary": {**base["summary"], "what": f"承認できる人がいません: 計画 v{d.version}（{t.title}）",
                                "excerpt": "メンバーを足すか、確認を「依頼者」にしてください"},
                    "waiting_since": _iso(d.created_at)})
    if d is not None and "confirm_plan" in names:
        out.append({**base, "id": f"approval:plan-{d.id}", "kind": "approval", "waiting_since": _iso(d.created_at)})
    if d is not None and {"final_check", "approve_final"} & names:
        out.append({**base, "id": f"final_check:{d.id}", "kind": "final_check",
                    "ref": {**base["ref"], "approval_id": d.final_approval_id},
                    "waiting_since": _iso(d.settled_notified_at or d.confirmed_at)})
    if item is not None and "verify" in names:
        # N2 (theme 18): the parent's assignee or an owner may verify, whoever does it first; the row says so
        out.append({**base, "id": f"verification:{item.id}", "kind": "verification", "shared": True,
                    "waiting_since": _iso(t.completed_at)})
    if "accept" in names:
        out.append({**base, "id": f"acceptance:{t.id}", "kind": "acceptance", "waiting_since": _iso(t.requested_at)})
    stalled = bool(t.member_id) and t.status in OPEN and wi.is_stalled(t, datetime.now(timezone.utc))
    if stalled and names - {"delete"}:
        out.append({**base, "id": f"stall:{t.id}", "kind": "stall", "waiting_since": _iso(t.last_transition_at)})
    for o in out:
        o["stalled"] = stalled
    return out


_CH_NAMES: dict = {}


def _channel_name(db, channel_id) -> Optional[str]:
    if not channel_id:
        return None
    if channel_id not in _CH_NAMES:
        ch = db.get(Channel, channel_id)
        _CH_NAMES[channel_id] = ch.name if ch is not None else None
    return _CH_NAMES[channel_id]


def _approval_time(db, approval_id) -> Optional[str]:
    a = db.get(ApprovalRequest, approval_id) if approval_id else None
    return _iso(getattr(a, "created_at", None)) if a is not None else None


def collect(db: Session, ctx) -> list:
    """Every item this person can act on, one per task, oldest wait first."""
    ws_id = ctx.workspace.id
    projects = {p.id: p for p in db.execute(select(Project).where(Project.workspace_id == ws_id,
                                                                  Project.status == "active")).scalars()}
    closed = {p for (p,) in db.execute(select(Project.id).where(Project.workspace_id == ws_id,
                                                                Project.status == "archived"))}  # U9 A-1: out of the inbox
    # the same lazy sync the single-task read runs (person approvals, submitted children)
    notices = dec._Notices()
    for d in db.execute(select(dec.Decomp).join(ProjectTask, ProjectTask.id == dec.Decomp.parent_task_id)
                        .where(ProjectTask.project_id.in_(list(projects)), dec.Decomp.status.in_(dec.LIVE))).scalars():
        dec.sync_plan(db, ctx, d, notices)
    db.commit()
    notices.flush()
    # U9: workflow runs too — a finished step's next task (or its gate) reaches the inbox without waiting
    # for someone to open the run (the same lazy sync GET /v1/oadev/workflow-runs/{rid} runs)
    from app.oadev import workflows as wf
    for run in db.execute(select(wf.WfRun).where(wf.WfRun.workspace_id == ws_id, wf.WfRun.status.in_(wf.OPEN),
                                                 wf.WfRun.project_id.in_(list(projects)))).scalars().all():
        wf._sync_commit(db, ctx, run)
    submitted = select(dec.Item.task_id).where(dec.Item.status == "submitted", dec.Item.task_id.isnot(None))
    tasks = db.execute(select(ProjectTask).where(
        ProjectTask.project_id.in_(list(projects)),
        (ProjectTask.status.in_(OPEN)) | (ProjectTask.id.in_(submitted)))).scalars().all() if projects else []
    by_task = {}
    linked_approvals = set()
    for t in tasks:
        items = _task_items(db, ctx, projects[t.project_id], t, set())
        for it in items:
            if it["ref"].get("approval_id"):
                linked_approvals.add(it["ref"]["approval_id"])
        if items:
            best = min(items, key=lambda i: RANK[i["kind"]])
            by_task[t.id] = sig.classify(best, t)
    out = list(by_task.values())

    # upstream approvals this person can decide that no task above stands for (tool runs etc.)
    from app.services import approvals as svc
    links = {}
    for a in db.execute(select(ApprovalRequest).where(ApprovalRequest.workspace_id == ws_id,
                                                      ApprovalRequest.status == "pending")).scalars():
        if a.id in linked_approvals or not svc.can_resolve(a, ctx.viewer.email, ctx.role):
            continue
        from app.oadev.selfcheck import approval_veto   # U8 / U9: never offer someone the check of their own work
        if approval_veto(db, a, ctx.viewer.email):
            continue
        if a.channel_name not in links:
            row = db.execute(select(ProjectChannel.project_id).join(Channel, Channel.id == ProjectChannel.channel_id)
                             .where(Channel.workspace_id == ws_id, Channel.name == a.channel_name)).first()
            links[a.channel_name] = row[0] if row else None
        pid = links[a.channel_name]
        if pid in closed:
            continue
        out.append({"id": f"approval:{a.id}", "kind": "approval", "stalled": False, "level": "action", "section": "action",
                    "ref": {"project_id": pid, "channel": a.channel_name, "approval_id": a.id,
                            "link": f"/c/{a.channel_name}"},
                    "summary": {"what": a.action, "where": projects[pid].name if pid in projects else a.channel_name,
                                "who": a.requested_by},
                    "details": a.details, "risk": a.risk,
                    "actions": [{"name": "approve", "method": "POST", "path": f"/v1/approvals/{a.id}/approve", "needs": ["note?"]},
                                {"name": "reject", "method": "POST", "path": f"/v1/approvals/{a.id}/reject", "needs": ["note"]}],
                    "occurred_at": _iso(a.created_at), "waiting_since": _iso(a.created_at)})

    # mentions addressed to this person (upstream signals): unread ones, and read ones for READ_INFO_KEEP_DAYS
    cutoff = sig.read_cutoff()
    roles: dict = {}
    for n in db.execute(select(NotificationRecord).where(
            NotificationRecord.workspace_id == ws_id, NotificationRecord.kind == "mention",
            NotificationRecord.recipient_email == ctx.viewer.email,
            (NotificationRecord.is_read.is_(False)) | (NotificationRecord.read_at >= cutoff),
            NotificationRecord.status == "active")).scalars():
        ch = n.channel_name or n.thread_id
        pid = None
        if ch:
            row = db.execute(select(ProjectChannel.project_id).join(Channel, Channel.id == ProjectChannel.channel_id)
                             .where(Channel.workspace_id == ws_id, Channel.name == ch)).first()
            pid = row[0] if row else None
        if pid in closed:
            continue
        out.append({"id": f"mention:{n.id}", "kind": "mention", "stalled": False, "level": "info", "section": "info",
                    "read": bool(n.is_read), "read_at": _iso(n.read_at),
                    "ref": {"project_id": pid, "channel": ch, "notification_id": n.id, "link": f"/c/{ch}" if ch else None},
                    "summary": {"what": _mention_title(n, ch, _role_called(db, ws_id, pid, ctx.viewer.email, n.message, roles)),
                                "where": projects[pid].name if pid in projects else ch,
                                "who": n.created_by, "excerpt": (n.message or "")[:200]},
                    "actions": [], "occurred_at": _iso(n.created_at), "waiting_since": _iso(n.created_at)})
    # N2: notices a person should get (a task they asked for is done, a project closed, added, made a representative)
    from app.oadev import infonotes
    for n in db.execute(select(NotificationRecord).where(
            NotificationRecord.workspace_id == ws_id, NotificationRecord.kind.in_(infonotes.KINDS),
            NotificationRecord.recipient_email == ctx.viewer.email,
            (NotificationRecord.is_read.is_(False)) | (NotificationRecord.read_at >= cutoff),
            NotificationRecord.status == "active")).scalars():
        pid = (n.action_ref or "").split(":", 1)[1] if (n.action_ref or "").startswith("project:") else None
        link = n.link_url or None
        tid = link.split("/tasks/", 1)[1] if link and "/tasks/" in link else None
        out.append({"id": f"notice:{n.id}", "kind": "notice", "stalled": False, "level": "info", "section": "info",
                    "read": bool(n.is_read), "read_at": _iso(n.read_at), "notice": n.kind,
                    "ref": {"project_id": pid, "notification_id": n.id, "link": link, **({"task_id": tid} if tid else {})},
                    "summary": {"what": n.title, "where": projects[pid].name if pid in projects else None,
                                "who": None, "excerpt": (n.message or "")[:200]},
                    "actions": [], "occurred_at": _iso(n.created_at), "waiting_since": _iso(n.created_at)})
    # N3 (theme 8): an approval says what it is about (a plan / a workflow gate / a final check), with its task
    from app.oadev import approvalinfo
    for o in out:
        aid = o["ref"].get("approval_id")
        if o["kind"] in ("approval", "final_check") and aid:
            info = approvalinfo.about(db, aid)
            if info is not None:
                o["about"] = {"kind": info["kind"], "label": info["label"]}
                if info.get("task_id") and not o["ref"].get("task_id"):
                    o["ref"]["task_id"] = info["task_id"]
                    o["ref"]["link"] = f"/projects/{info['project_id']}/tasks/{info['task_id']}"
    out.sort(key=sort_key)
    return out


def _role_called(db, ws_id, pid, email, message, cache) -> Optional[str]:
    """N2 (theme 9): the role this person was called as — a post that says @<handle> of a role they represent."""
    if not pid or not email or "@" not in (message or ""):
        return None
    if pid not in cache:
        from app.oadev import org
        units = db.execute(select(org.Unit).where(org.Unit.project_id == pid)).scalars().all()
        by_phase = org._assignment_members(db, pid) if units else {}
        reps = {u.id: org.representative_id(u, by_phase) for u in units}
        who = org.people(db, ws_id, reps.values()) if units else {}
        mine = (email or "").strip().lower()
        cache[pid] = [(u.handle, u.name) for u in sorted(units, key=lambda x: (x.position, x.name))
                      if (who.get(reps[u.id]) or {}).get("kind") == "human"
                      and str((who.get(reps[u.id]) or {}).get("ref") or "").strip().lower() == mine]
    for handle, name in cache[pid]:
        if f"@{handle}" in message:
            return name
    return None


def _mention_title(n, ch, role: Optional[str] = None) -> str:
    """The row's line in Japanese (no "mentioned you in", no "human:"): who called you, and where — and, for a
    team mention, as which role's representative (N2, theme 9)."""
    who = (n.title or "").split(" mentioned you", 1)[0].strip() or (n.created_by or "").split(":", 1)[-1]
    called = f"「{role}」の代表としてあなたを呼びました" if role else "あなたを呼びました"
    return f"{who} が{called}" + (f"（{ch}）" if ch and not ch.startswith("channel-") else "")


def sort_key(i: dict) -> tuple:
    """N1: the sections first (action → stopped → notices, read notices last), then U9 A-2's fixed order of kinds
    (approval → final check → verification → acceptance → mention → stall), then the oldest wait first."""
    return (SECTION_ORDER.get(i.get("section"), 3), int(bool(i.get("read"))), ORDER.get(i["kind"], 9),
            i["waiting_since"] or "9999", i["id"])


def counts(items: list) -> dict:
    """The old totals (rows not yet read) plus `signals` — the one count the badges use (app.oadev.signals)."""
    by_kind, by_project = {k: 0 for k in KINDS}, {}
    for i in items:
        if i.get("read"):
            continue
        by_kind[i["kind"]] += 1
        pid = i["ref"].get("project_id")
        if pid:
            by_project[pid] = by_project.get(pid, 0) + 1
    return {"total": sum(by_kind.values()), "by_kind": by_kind, "by_project": by_project, "signals": sig.summarize(items)}


def _person(db, network, token, authorization):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, err
    if not wi.is_person(ctx):
        return None, json_response(ResponseCode.FORBIDDEN, "The inbox is for people (sign in)")
    return ctx, None


@router.get("/oadev/inbox")
def inbox(network: str = Query(...), kind: Optional[str] = Query(None), project: Optional[str] = Query(None),
          section: Optional[str] = Query(None),
          cursor: Optional[str] = Query(None), limit: int = Query(DEFAULT_LIMIT),
          db: Session = Depends(get_db), x_workspace_token: Optional[str] = Header(None),
          authorization: Optional[str] = Header(None)):
    ctx, err = _person(db, network, x_workspace_token, authorization)
    if err:
        return err
    if kind and kind not in KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"kind must be one of {', '.join(KINDS)}")
    items = collect(db, ctx)
    c = counts(items)
    if project:   # N1: the totals and tabs follow the project filter; the badges (signals) stay the whole picture
        pc = counts([i for i in items if i["ref"].get("project_id") == project])
        c = {**pc, "signals": c["signals"], "workspace_total": c["total"]}
    shown = [i for i in items if (not kind or i["kind"] == kind) and (not project or i["ref"].get("project_id") == project)
             and (not section or i.get("section") == section)]
    if cursor:
        after = _decode(cursor)
        if after is None:
            return json_response(ResponseCode.BAD_REQUEST, "bad cursor")
        if len(after) != 5:
            return json_response(ResponseCode.BAD_REQUEST, "bad cursor")
        shown = [i for i in shown if sort_key(i) > tuple(after)]
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    page = shown[:limit]
    nxt = _encode(list(sort_key(page[-1]))) if len(shown) > limit else None
    return success_response({"items": page, "counts": c, "cursor": nxt})


@router.get("/oadev/home/summary")
def home_summary(network: str = Query(...), since: Optional[str] = Query(None), until: Optional[str] = Query(None),
                 limit: int = Query(5, ge=1, le=50), db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """What happened since the person last looked at home: done tasks, decisions, new Issues, cost.
    The window is since < at <= until (until defaults to now); the daily tab asks it for today and for yesterday."""
    ctx, err = _person(db, network, x_workspace_token, authorization)
    if err:
        return err
    now = datetime.now(timezone.utc)
    try:
        t0 = datetime.fromisoformat(since.replace("Z", "+00:00")) if since else now - timedelta(hours=24)
        t1 = datetime.fromisoformat(until.replace("Z", "+00:00")) if until else now
    except ValueError:
        return json_response(ResponseCode.BAD_REQUEST, "since and until must be ISO times")
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=timezone.utc)
    if t1.tzinfo is None:
        t1 = t1.replace(tzinfo=timezone.utc)
    if t1 <= t0:
        return json_response(ResponseCode.BAD_REQUEST, "until must be after since")
    ws_id = ctx.workspace.id
    pids = [p for (p,) in db.execute(select(Project.id).where(Project.workspace_id == ws_id))]
    names = dict(db.execute(select(Project.id, Project.name).where(Project.workspace_id == ws_id)).all())
    done = db.execute(select(ProjectTask).where(ProjectTask.project_id.in_(pids), ProjectTask.status == "done",
                                                ProjectTask.completed_at > t0, ProjectTask.completed_at <= t1)
                      .order_by(ProjectTask.completed_at.desc())).scalars().all() if pids else []
    decisions = []
    for a in db.execute(select(ApprovalRequest).where(ApprovalRequest.workspace_id == ws_id,
                                                      ApprovalRequest.status.in_(("approved", "rejected")),
                                                      ApprovalRequest.resolved_at > t0, ApprovalRequest.resolved_at <= t1)).scalars():
        decisions.append({"kind": "approval", "what": a.action, "result": a.status, "by": a.resolved_by, "at": _iso(a.resolved_at)})
    for v, it in db.execute(select(dec.Verification, dec.Item).join(dec.Item, dec.Item.id == dec.Verification.item_id)
                            .where(dec.Verification.verified_at > t0, dec.Verification.verified_at <= t1)).all():
        decisions.append({"kind": "verification", "what": it.title, "result": v.result, "by": v.verifier, "at": _iso(v.verified_at)})
    for d, parent in db.execute(select(dec.Decomp, ProjectTask).join(ProjectTask, ProjectTask.id == dec.Decomp.parent_task_id)
                                .where(ProjectTask.project_id.in_(pids), dec.Decomp.final_checked_at > t0, dec.Decomp.final_checked_at <= t1)).all() if pids else []:
        decisions.append({"kind": "final_check", "what": parent.title, "result": d.final_status, "by": d.final_checked_by,
                          "at": _iso(d.final_checked_at)})
    decisions.sort(key=lambda x: x["at"] or "", reverse=True)
    issues = db.execute(select(Issue).where(Issue.workspace_id == ws_id, Issue.created_at > t0, Issue.created_at <= t1)
                        .order_by(Issue.created_at.desc())).scalars().all()
    from app.oadev.metrics import usage_totals   # U9 B-9: the same sum the metrics and the overview use
    cost = {**usage_totals(db, None, t0, t1, workspace_id=ws_id), "scope": "workspace"}   # outside projects included
    return success_response({
        "since": _iso(t0), "until": _iso(t1),
        "completed": {"count": len(done), "items": [{"id": t.id, "title": t.title, "project_id": t.project_id,
                                                     "project": names.get(t.project_id), "by": _who(t),
                                                     "at": _iso(t.completed_at)} for t in done[:limit]]},
        "decisions": {"count": len(decisions), "items": decisions[:limit]},
        "issues": {"count": len(issues), "items": [{"id": i.id, "number": i.number, "title": i.title, "at": _iso(i.created_at)}
                                                   for i in issues[:limit]]},
        "cost": cost,
    })
