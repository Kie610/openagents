"""One way to count what wants a person (OAdev fork, notify redesign N1, 2026-11-30).

Kie's badge rule: an ordinary notice is a blue dot (no number), something that needs this person is a red count,
and red wins when both are there — the same on home, the rail, projects, channels, tasks and Issues. Every one of
those reads the numbers made here (GET /v1/oadev/signals, and the inbox's `counts`), never its own.

Levels and sections of an inbox row (design doc `openagents-notify-redesign-2026-11-30.md` §1, §3):

    level "action" (red)  approval, final check, verification, acceptance, and a stall that was reminded or escalated
    level "info"   (blue) a stall nobody has been reminded of yet (section "stopped"), mentions and other notices
                          (section "info"); a read notice stays listed for READ_INFO_KEEP_DAYS, without colour

Decided by Kie (2026-11-30): only a reminded / escalated stall is red; read notices leave the list after 30 days.
"""
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, Query
from sqlalchemy.orm import Session
from typing import Optional

from app.database import get_db
from app.oadev.projects_router import router
from app.response import success_response

ACTION_KINDS = ("approval", "final_check", "verification", "acceptance")
READ_INFO_KEEP_DAYS = 30   # N-d (Kie 2026-11-30): a read notice leaves the list after this many days


def stall_is_red(task) -> bool:
    """N-c (Kie 2026-11-30): a stall is red only once a reminder or an escalation was sent for it."""
    return (task.remind_count or 0) > 0 or task.escalated_at is not None


def read_cutoff(now: Optional[datetime] = None) -> datetime:
    return (now or datetime.now(timezone.utc)) - timedelta(days=READ_INFO_KEEP_DAYS)


def classify(item: dict, task=None) -> dict:
    """Set `level` and `section` on an inbox row (in place) and return it."""
    kind = item["kind"]
    if kind in ACTION_KINDS:
        item["level"], item["section"] = "action", "action"
    elif kind == "stall":
        red = task is not None and stall_is_red(task)
        item["level"], item["section"] = ("action", "action") if red else ("info", "stopped")
        item["reminded"] = red
    elif kind == "no_approver":       # N3: nobody else can approve the plan — stopped, a notice (blue)
        item["level"], item["section"] = "info", "stopped"
    else:
        item["level"], item["section"] = "info", "info"
    return item


def _bump(table: dict, key, red: bool) -> None:
    if not key:
        return
    cell = table.setdefault(key, {"red": 0, "blue": False})
    if red:
        cell["red"] += 1
    else:
        cell["blue"] = True


def summarize(items: list) -> dict:
    """Red counts and blue flags for every place a badge is shown. Read notices count for nothing."""
    out = {"home": {"red": 0, "blue": False}, "projects": {}, "channels": {}, "tasks": {}, "project_tasks": {},
           "sections": {"action": 0, "stopped": 0, "info": 0},
           "kinds": {}}
    for i in items:
        if i.get("read"):
            continue
        red = i.get("level") == "action"
        ref = i.get("ref") or {}
        out["sections"][i.get("section", "info")] += 1
        out["kinds"][i["kind"]] = out["kinds"].get(i["kind"], 0) + 1
        if red:
            out["home"]["red"] += 1
        else:
            out["home"]["blue"] = True
        _bump(out["projects"], ref.get("project_id"), red)
        _bump(out["channels"], ref.get("channel"), red)
        _bump(out["tasks"], ref.get("task_id"), red)
        if ref.get("task_id"):
            _bump(out["project_tasks"], ref.get("project_id"), red)   # the project's 「タスク」 entry
    return out


@router.get("/oadev/signals")
def signals(network: str = Query(...), db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """The person's badges: {home, projects, channels, tasks: {red, blue}, sections, kinds, as_of}. Read only."""
    from app.oadev.inbox import _person, collect
    ctx, err = _person(db, network, x_workspace_token, authorization)
    if err:
        return err
    return success_response({**summarize(collect(db, ctx)), "as_of": datetime.now(timezone.utc).isoformat()})
