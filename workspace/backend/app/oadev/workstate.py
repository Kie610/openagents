"""A task's state as it really is (Kie 2026-12-01, design `openagents-gate-task-state-design-2026-12-01.md`, case B).

The stored status (`requested` / `accepted` / `in_progress` / `done` / `declined`) is the assignee's own progress:
`done` means "my part is finished". Whether the work is finished depends on what the task belongs to, and that is
decided here, in one place, from the things that hold the answer — nothing is stored twice:

    stored     belongs to                                   work_state
    done       a workflow step waiting for its gate         awaiting_approval      (完了報告 column, 90 %)
    done       a decomposition item not yet verified        awaiting_verification  (完了報告 column, 90 %)
    done       a step / item that was returned              returned               (closed; its next attempt is another task)
    done       anything else (or approved / verified)       done
    other      —                                            the stored status

`closed_at` is when the work really closed (the gate's approval, the verification); `completed_at` stays the time the
assignee pressed 完了. Tasks that belong to neither a workflow nor a decomposition are unchanged: work_state is the
stored status and closed_at is completed_at.
"""
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

STATES = ("requested", "accepted", "in_progress", "awaiting_approval", "awaiting_verification", "returned", "done",
          "declined")
AWAITING = ("awaiting_approval", "awaiting_verification")
# the work is not finished: open in the stored sense, or waiting for someone's check
UNFINISHED = ("requested", "accepted", "in_progress") + AWAITING


def _requires_approval(run, step_key: str) -> bool:
    for s in ((run.snapshot or {}).get("steps") or []) if run is not None else []:
        if s.get("key") == step_key:
            return bool(s.get("requires_approval"))
    return False


def states(db: Session, tasks: Iterable) -> dict:
    """{task_id: {"work_state": str, "closed_at": datetime | None}} for many tasks, in a fixed number of queries."""
    from app.oadev.models import (OadevDecompositionItem as Item, OadevTaskVerification as Ver,
                                  OadevWorkflowRun as Run, OadevWorkflowStep as Step)
    tasks = list(tasks)
    out = {}
    done_ids = [t.id for t in tasks if t.status == "done"]
    steps, runs, items, vers = {}, {}, {}, {}
    if done_ids:
        for s in db.execute(select(Step).where(Step.task_id.in_(done_ids)).order_by(Step.started_at)).scalars():
            steps[s.task_id] = s                                    # the latest step that task stood for
        run_ids = {s.run_id for s in steps.values()}
        if run_ids:
            runs = {r.id: r for r in db.execute(select(Run).where(Run.id.in_(list(run_ids)))).scalars()}
        for i in db.execute(select(Item).where(Item.task_id.in_(done_ids)).order_by(Item.attempt)).scalars():
            items[i.task_id] = i
        for v in db.execute(select(Ver).where(Ver.task_id.in_(done_ids)).order_by(Ver.verified_at)).scalars():
            vers[v.task_id] = v                                     # the latest verification of that task
    for t in tasks:
        if t.status != "done":
            out[t.id] = {"work_state": t.status, "closed_at": None}
            continue
        state, closed = "done", t.completed_at
        s, i, v = steps.get(t.id), items.get(t.id), vers.get(t.id)
        if s is not None:
            if s.status == "waiting_approval" or (s.status == "active" and _requires_approval(runs.get(s.run_id), s.step_key)):
                state, closed = "awaiting_approval", None           # (active: the gate opens on the run's next read)
            elif s.status == "returned":
                state, closed = "returned", s.finished_at or t.completed_at
            elif s.finished_at is not None:
                closed = s.finished_at
        elif i is not None:
            if i.status == "accepted":
                closed = v.verified_at if v is not None and v.result != "returned" else (i.updated_at or t.completed_at)
            elif i.status == "returned" or (v is not None and v.result == "returned"):
                state, closed = "returned", v.verified_at if v is not None else (i.updated_at or t.completed_at)
            elif i.status != "cancelled":
                state, closed = "awaiting_verification", None
        elif v is not None and v.result == "returned":
            state, closed = "returned", v.verified_at
        out[t.id] = {"work_state": state, "closed_at": closed}
    return out


def one(db: Session, t) -> dict:
    return states(db, [t])[t.id]


def iso(v: Optional[datetime]) -> Optional[str]:
    from app.oadev.workitems import iso as _iso
    return _iso(v)
