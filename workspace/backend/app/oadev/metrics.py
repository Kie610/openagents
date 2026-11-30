"""Project metrics and the cross-project overview (OAdev fork, U5).

    GET /v1/projects/{pid}/metrics?network=&range=14d|30d|90d
    GET /v1/oadev/overview?network=

Everything is computed from times the database already holds (a task's
requested / responded / started / completed / last transition, plan and
verification times, upstream approvals, usage records) — no estimates. The
overview's rows come from the same compute() as the project metrics, so the
two can never disagree (one source of counts, as with the inbox).

State on a past day is rebuilt from each task's timestamps (requested →
accepted → in progress → done); a reopened task counts from its latest times.
Declined tasks are left out of the flow charts.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ApprovalRequest, Channel
from app.oadev import decomposition as dec
from app.oadev.models import Project, ProjectChannel, ProjectTask, UsageRecord
from app.oadev.projects_router import _load_project, _load_view, router
from app.oadev.stall import is_stalled
from app.response import ResponseCode, json_response, success_response

RANGES = {"14d": 14, "30d": 30, "90d": 90}
OPEN = ("requested", "accepted", "in_progress")


def _aware(v: Optional[datetime]) -> Optional[datetime]:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def _iso(v) -> Optional[str]:
    v = _aware(v) if isinstance(v, datetime) else v
    return v.isoformat() if v is not None else None


def percentile(values: list, p: float) -> Optional[float]:
    """Nearest-rank percentile (p in 0..100); None for no values."""
    if not values:
        return None
    xs = sorted(values)
    k = max(0, min(len(xs) - 1, int(round(p / 100 * len(xs) + 0.5)) - 1))
    return xs[k]


_UNSET = object()


def state_on(t: ProjectTask, end: datetime, closed_at=_UNSET) -> Optional[str]:
    """The task's state at the end of a day, rebuilt from its times. Kie 2026-12-01: a task counts as done when its
    work closed (closed_at: the gate's approval, the verification), not when its assignee pressed 完了 — until then
    it is still in progress (waiting for a check counts toward the time taken)."""
    c, s, r, q = (_aware(t.completed_at), _aware(t.started_at), _aware(t.responded_at), _aware(t.requested_at))
    if closed_at is _UNSET:                          # no work_state at hand: the work closed when it was completed
        closed_at = t.completed_at
    closed = _aware(closed_at) if closed_at is not None else None
    if t.status == "done" and closed and closed <= end:
        return "done"
    if s and s <= end:
        return "in_progress"
    if r and r <= end:
        return "accepted"
    if q and q <= end:
        return "requested"
    return None


def _hours(a, b) -> float:
    return round((_aware(b) - _aware(a)).total_seconds() / 3600, 2)


def waits(db: Session, project: Project, now: datetime) -> list:
    """Decisions this project waits on (anyone's), oldest first: verification, plan, final check, approvals."""
    out, linked = [], set()
    rows = db.execute(select(dec.Decomp, ProjectTask).join(ProjectTask, ProjectTask.id == dec.Decomp.parent_task_id)
                      .where(ProjectTask.project_id == project.id, dec.Decomp.status.in_(dec.LIVE))).all()
    for d, parent in rows:
        linked.update(x for x in (d.approval_id, d.final_approval_id) if x)
        if d.status == "pending_confirmation":
            out.append({"kind": "plan", "task_id": parent.id, "title": parent.title, "since": _iso(d.created_at)})
            continue
        for it in dec.latest_items(db, d):
            if it.status == "submitted" and it.task_id:
                child = db.get(ProjectTask, it.task_id)
                out.append({"kind": "verification", "task_id": it.task_id, "title": it.title,
                            "since": _iso(child.completed_at if child else d.confirmed_at)})
        if d.final_check != "none" and d.final_status == "pending" and d.settled_notified_at:
            out.append({"kind": "final_check", "task_id": parent.id, "title": parent.title, "since": _iso(d.settled_notified_at)})
    names = [n for (n,) in db.execute(select(Channel.name).join(ProjectChannel, ProjectChannel.channel_id == Channel.id)
                                       .where(ProjectChannel.project_id == project.id))]
    if names:
        for a in db.execute(select(ApprovalRequest).where(ApprovalRequest.workspace_id == project.workspace_id,
                                                          ApprovalRequest.status == "pending",
                                                          ApprovalRequest.channel_name.in_(names))).scalars():
            if a.id not in linked:
                out.append({"kind": "approval", "task_id": None, "title": a.action, "since": _iso(a.created_at)})
    out.sort(key=lambda w: w["since"] or "9999")
    return out


def usage_totals(db: Session, project_ids: Optional[list], t0: datetime, t1: datetime, workspace_id=None) -> dict:
    """U9 B-9: the one place cost is added up (project metrics, the overview, the home summary, the
    retrospective). Records attributed to these projects — or, with project_ids None, every record of the
    workspace (the home: usage outside projects included) — with t0 <= occurred_at <= t1. Amounts are the
    tools' reported values only; reported_usd is None when no record reported one."""
    if project_ids is not None and not project_ids:
        return {"input_tokens": 0, "output_tokens": 0, "reported_usd": None, "records": 0}
    scope = UsageRecord.project_id.in_(list(project_ids)) if project_ids is not None else UsageRecord.workspace_id == workspace_id
    row = db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0),
                            func.sum(UsageRecord.reported_cost_usd), func.count(UsageRecord.id))
                     .where(scope, UsageRecord.occurred_at >= t0, UsageRecord.occurred_at <= t1)).one()
    return {"input_tokens": int(row[0]), "output_tokens": int(row[1]),
            "reported_usd": round(row[2], 4) if row[2] is not None else None, "records": int(row[3])}


def compute(db: Session, project: Project, days: int = 30, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.date()
    tasks = db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id)).scalars().all()
    flow = [t for t in tasks if t.status != "declined"]
    from app.oadev import workstate
    wst = workstate.states(db, tasks)                     # Kie 2026-12-01: what is really finished, and when
    closed_at = {tid: v["closed_at"] for tid, v in wst.items()}
    delivered = {tid for tid, v in wst.items() if v["work_state"] == "done"}   # returned work closes, delivers nothing
    open_tasks = [t for t in tasks if t.status in OPEN]

    wip = {s: sum(1 for t in tasks if t.status == s) for s in OPEN}
    ages = [_hours(t.requested_at, now) for t in open_tasks if t.requested_at]
    w = waits(db, project, now)

    day_list = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    cfd, burndown, throughput = [], [], []
    for d in day_list:
        end = datetime.combine(d, time.max, tzinfo=timezone.utc)
        counts = {"requested": 0, "accepted": 0, "in_progress": 0, "done": 0}
        for t in flow:
            s = state_on(t, end, closed_at.get(t.id))
            if s:
                counts[s] += 1
        cfd.append({"date": d.isoformat(), **counts})
        burndown.append({"date": d.isoformat(), "remaining": counts["requested"] + counts["accepted"] + counts["in_progress"]})
        throughput.append({"date": d.isoformat(), "done": sum(1 for t in flow if t.id in delivered and closed_at.get(t.id)
                                                               and _aware(closed_at[t.id]).date() == d)})

    since = datetime.combine(day_list[0], time.min, tzinfo=timezone.utc)
    points = [{"task_id": t.id, "title": t.title, "completed_at": _iso(closed_at[t.id]), "hours": _hours(t.started_at, closed_at[t.id])}
              for t in flow if t.id in delivered and t.started_at and closed_at.get(t.id) and _aware(closed_at[t.id]) >= since]
    hrs = [p["hours"] for p in points]

    load = {}
    for t in open_tasks:
        who = t.assignee_label or "—"
        row = load.setdefault(who, {"assignee": who, "requested": 0, "accepted": 0, "in_progress": 0})
        row[t.status] += 1

    cost_by_day = {d.isoformat(): {"date": d.isoformat(), "input_tokens": 0, "output_tokens": 0} for d in day_list}
    until = datetime.combine(day_list[-1], time.max, tzinfo=timezone.utc)
    for u in db.execute(select(UsageRecord).where(UsageRecord.project_id == project.id,
                                                  UsageRecord.occurred_at >= since, UsageRecord.occurred_at <= until)).scalars():
        key = _aware(u.occurred_at).date().isoformat()
        if key in cost_by_day:
            cost_by_day[key]["input_tokens"] += int(u.input_tokens or 0)
            cost_by_day[key]["output_tokens"] += int(u.output_tokens or 0)
    totals = usage_totals(db, [project.id], since, until)

    parent_of, item_of = {}, {}
    for item, d in db.execute(select(dec.Item, dec.Decomp).join(dec.Decomp, dec.Decomp.id == dec.Item.decomposition_id)
                              .where(dec.Item.task_id.in_([t.id for t in tasks])).order_by(dec.Item.attempt)).all() if tasks else []:
        parent_of[item.task_id] = d.parent_task_id
        item_of[item.task_id] = item
    # U10 / B-11: the assignee by display name (people) or agent name, as everywhere else
    from app.models import User
    from app.oadev.models import ProjectMember
    names = {}
    mids = {t.member_id for t in tasks if t.member_id}
    if mids:
        for m, u in db.execute(select(ProjectMember, User).outerjoin(User, User.id == ProjectMember.user_id)
                               .where(ProjectMember.id.in_(list(mids)))).all():
            names[m.id] = m.agent_name if m.member_kind == "agent" else ((u.display_name or u.email) if u else None)
    gantt = [{"task_id": t.id, "parent_id": parent_of.get(t.id), "title": t.title, "status": t.status,
              # U10 W1: the item key / predecessors / stage of a sub-task (lineage, 先行, progress by stage)
              "item_key": item_of[t.id].item_key if t.id in item_of else None,
              "after": list(item_of[t.id].after_keys or []) if t.id in item_of else [],
              "stage": dec.item_stage(db, item_of[t.id]) if t.id in item_of else (
                  "awaiting" if wst[t.id]["work_state"] == "awaiting_approval" else
                  "cancelled" if wst[t.id]["work_state"] == "returned" else None),
              "work_state": wst[t.id]["work_state"], "closed_at": _iso(wst[t.id]["closed_at"]),
              "assignee": names.get(t.member_id) or t.assignee_label, "planned_start": t.planned_start.isoformat() if t.planned_start else None,
              "due_date": t.due_date.isoformat() if t.due_date else None, "started_at": _iso(t.started_at),
              "completed_at": _iso(t.completed_at), "overdue": bool(t.due_date and t.due_date < today and t.status != "done")}
             for t in flow]

    return {
        "range_days": days, "generated_at": _iso(now),
        # U9 B-9: every figure carries its period (the UI labels it 「過去n日間（m/d–m/d）」)
        "period": {"from": day_list[0].isoformat(), "to": day_list[-1].isoformat(), "days": days, "tz": "UTC"},
        "now": {"wip": wip, "waits": {"count": len(w), "oldest_since": w[0]["since"] if w else None, "items": w},
                "age": {"median": percentile(ages, 50), "p85": percentile(ages, 85), "max": max(ages) if ages else None},
                "stalled": sum(1 for t in open_tasks if t.member_id and is_stalled(t, now))},
        "cfd": cfd, "burndown": burndown, "throughput": throughput,
        "cycle": {"points": points, "median": percentile(hrs, 50), "p85": percentile(hrs, 85)},
        "load": sorted(load.values(), key=lambda r: -(r["requested"] + r["accepted"] + r["in_progress"])),
        "cost": list(cost_by_day.values()), "cost_reported_usd": totals["reported_usd"], "cost_totals": totals,
        "gantt": gantt,
        "last_activity": _iso(max((_aware(t.last_transition_at or t.requested_at) for t in tasks
                                   if (t.last_transition_at or t.requested_at)), default=None)),
        "oldest_item_since": _iso(min((_aware(t.requested_at) for t in open_tasks if t.requested_at), default=None)),
    }


def task_progress(status: str, stage: Optional[str]) -> Optional[int]:
    """U10 案1: a task's progress from its state (the same table as the UI's taskProgress): requested / accepted 0,
    in progress 50, reported but not verified 90, verified / done 100; cancelled or declined → None (left out)."""
    if stage == "cancelled" or status == "declined":
        return None
    if stage in ("verified", "awaiting", "in_progress", "accepted", "todo"):
        return {"verified": 100, "awaiting": 90, "in_progress": 50}.get(stage, 0)
    return {"done": 100, "in_progress": 50}.get(status, 0)


def _period_days(start: Optional[str], end: Optional[str]) -> Optional[int]:
    """Days a task spans, end day included; None when undated or reversed (a same-day task is one day)."""
    if not start or not end:
        return None
    d = (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days
    return None if d < 0 else d + 1


def rollup(children: list) -> dict:
    """Σ(days × pct) / Σ days over (pct, start, end) children with a period (R1); undated ones are counted as excluded
    (R2); the span is the earliest start to the latest end (R3). Rounds half up, as the UI's Math.round does."""
    num = den = counted = excluded = 0
    lo = hi = None
    for pct, start, end in children:
        if start:
            lo = start if lo is None else min(lo, start)
        if end:
            hi = end if hi is None else max(hi, end)
        if pct is None:
            continue
        d = _period_days(start, end)
        if not d:
            excluded += 1
            continue
        num += d * pct
        den += d
        counted += 1
    return {"pct": int(num / den + 0.5) if den else None, "start": lo, "end": hi, "counted": counted, "excluded": excluded}


def project_progress(gantt: list) -> dict:
    """U10: the project's roll-up progress — R1 over every real task (one with no sub-tasks in the project), so nested
    parents are not averaged again (R4); the same as the W1 timeline's parent rows (u10.ts projectProgress)."""
    ids = {r["task_id"] for r in gantt}
    parents = {r["parent_id"] for r in gantt if r["parent_id"] in ids}
    return rollup([(task_progress(r["status"], r.get("stage")), r["planned_start"], r["due_date"])
                   for r in gantt if r["task_id"] not in parents])


def overview_row(project: Project, m: dict) -> dict:
    """One row of the overview, read off the project's own metrics (one source)."""
    wip = m["now"]["wip"]
    prog = project_progress(m["gantt"])
    return {
        "project_id": project.id, "name": project.name,
        "icon": getattr(project, "icon", None) or None,   # U11-5
        # U10 (Kie, 2026-11-28): the project's roll-up progress, duration-weighted like the W1 parent rows
        "progress_pct": prog["pct"], "progress_counted": prog["counted"], "progress_excluded": prog["excluded"],
        "open": wip["requested"] + wip["accepted"] + wip["in_progress"], "in_progress": wip["in_progress"],
        "stalled": m["now"]["stalled"], "waits": m["now"]["waits"]["count"], "oldest_wait_since": m["now"]["waits"]["oldest_since"],
        "throughput_7d": sum(d["done"] for d in m["throughput"][-7:]),
        "cycle_median_30d_hours": m["cycle"]["median"],
        "oldest_item_since": m["oldest_item_since"],
        "tokens_7d": sum(d["input_tokens"] + d["output_tokens"] for d in m["cost"][-7:]),
        "status": getattr(project, "status", "active"),
        "last_activity": m["last_activity"],
    }


@router.get("/projects/{project_id}/metrics")
def project_metrics(project_id: str, network: str = Query(...), range: str = Query("30d"), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if range not in RANGES:
        return json_response(ResponseCode.BAD_REQUEST, f"range must be one of {', '.join(RANGES)}")
    return success_response(compute(db, project, RANGES[range]))


@router.get("/oadev/overview")
def overview(network: str = Query(...), include_closed: bool = Query(False), db: Session = Depends(get_db),
             x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    q = select(Project).where(Project.workspace_id == ctx.workspace.id)
    if not include_closed:   # U9 A-1: closed projects are out of the default overview
        q = q.where(Project.status == "active")
    projects = db.execute(q.order_by(Project.created_at)).scalars().all()
    now = datetime.now(timezone.utc)
    return success_response({"rows": [overview_row(p, compute(db, p, 30, now)) for p in projects], "generated_at": _iso(now)})
