# -*- coding: utf-8 -*-
"""OAdev fork — a task's state as it really is (Kie 2026-12-01, design case B, app.oadev.workstate).

A task whose assignee pressed 完了 is not finished while its workflow step waits for the gate, or while its
decomposition item waits for the verification: work_state says so, the metrics count it as finished only when the
work closed, and closing the project counts it as unfinished. Tasks that belong to neither are unchanged."""
from app.oadev.models import ProjectTask

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _tact, _task
from tests.test_oadev_workflows import _get, _start, _task_of, _wf


def _row(client, ws, pid, tid, who="adam"):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}", params={"network": ws["id"]}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]["task"]


def _listed(client, ws, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks", params={"network": ws["id"], "limit": 200}, headers=_bearer("adam", ws))
    return next(t for t in r.json()["data"]["tasks"] if t["id"] == tid)


def _gate_project(client, ws):
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "状態の連動", "create_channels": True}, headers=_tok(ws))
    pid = r.json()["data"]["id"]
    mid = _add_member(client, ws, pid, "agent", "agent-alpha")
    client.post(f"/v1/projects/{pid}/assignments", json={"network": ws["id"], "phase": "research", "member_id": mid},
                headers=_tok(ws))
    adam = _bearer("adam", ws)
    wf = _wf(client, ws, adam, pid, steps=[{"key": "review", "phase": "research", "title": "レビュー",
                                            "requires_approval": True}]).json()["data"]["workflow"]
    rid = _start(client, ws, adam, wf["id"]).json()["data"]["run"]["id"]
    tid = _task_of(_get(client, ws, rid), "review")
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _agent(ws), pid, tid, a).status_code == 200, a
    return pid, rid, tid


def test_a_gated_step_is_awaiting_approval_until_approved(client, workspace, db, people):
    ws = workspace
    pid, rid, tid = _gate_project(client, ws)
    # right after 完了, even before anything reads the run (the gate opens lazily), the work is not finished
    t = _listed(client, ws, pid, tid)
    assert t["status"] == "done" and t["work_state"] == "awaiting_approval" and t["closed_at"] is None, t
    aid = _get(client, ws, rid)["steps"][0]["state"]["approval"]["id"]
    t = _row(client, ws, pid, tid)
    assert t["work_state"] == "awaiting_approval" and t["completed_at"], t

    # metrics: not delivered yet; closing the project counts it as unfinished
    m = client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"]}, headers=_bearer("adam", ws)).json()["data"]
    assert sum(d["done"] for d in m["throughput"]) == 0, m["throughput"]
    row = next(g for g in m["gantt"] if g["task_id"] == tid)
    assert row["work_state"] == "awaiting_approval" and row["stage"] == "awaiting", row     # 90 %

    assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=_bearer("adam", ws)).status_code == 200
    _get(client, ws, rid)
    t = _row(client, ws, pid, tid)
    assert t["work_state"] == "done" and t["closed_at"] and t["closed_at"] >= t["completed_at"], t
    m = client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"]}, headers=_bearer("adam", ws)).json()["data"]
    assert sum(d["done"] for d in m["throughput"]) == 1, m["throughput"]


def test_closing_counts_work_waiting_for_its_gate_as_unfinished(client, workspace, db, people):
    ws = workspace
    pid, rid, tid = _gate_project(client, ws)
    _get(client, ws, rid)
    r = client.post(f"/v1/projects/{pid}/close", json={"network": ws["id"]}, headers=_bearer("adam", ws))
    assert r.status_code == 200 and r.json()["data"]["open_tasks"] == 1, r.text


def test_a_rejected_gate_returns_the_task_and_the_next_attempt_is_open(client, workspace, db, people):
    ws = workspace
    pid, rid, tid = _gate_project(client, ws)
    aid = _get(client, ws, rid)["steps"][0]["state"]["approval"]["id"]
    r = client.post(f"/v1/approvals/{aid}/reject", json={"network": ws["id"], "note": "根拠が足りない"},
                    headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    run = _get(client, ws, rid)
    t = _row(client, ws, pid, tid)
    assert t["work_state"] == "returned" and t["returned"] is True and t["closed_at"], t
    tid2 = _task_of(run, "review")
    assert tid2 and tid2 != tid
    assert _row(client, ws, pid, tid2)["work_state"] == "requested"


def test_a_sub_task_waits_for_its_verification(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit")
    r = _decompose(client, ws, alpha, pid, parent, [{"key": "b", "title": "B を直す", "member_id": beta_mid}])
    did = r.json()["data"]["decomposition"]["id"]
    client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"]}, headers=bit)
    b = _item(_plan(client, ws, pid, parent), "b")["task"]["id"]
    _finish(client, ws, beta, pid, b)
    t = _row(client, ws, pid, b)
    assert t["status"] == "done" and t["work_state"] == "awaiting_verification" and t["closed_at"] is None, t
    assert _verify(client, ws, alpha, pid, b, "accepted").status_code == 200
    t = _row(client, ws, pid, b)
    assert t["work_state"] == "done" and t["closed_at"], t


def test_a_plain_task_is_unchanged(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    tid = _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="ふつうの仕事").json()["data"]["task"]["id"]
    assert _row(client, ws, pid, tid)["work_state"] == "requested"
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _agent(ws), pid, tid, a).status_code == 200
    t = _row(client, ws, pid, tid)
    assert t["work_state"] == "done" and t["closed_at"] == t["completed_at"], t
    assert db.get(ProjectTask, tid).status == "done"


def test_the_agent_notice_says_to_read_work_state():
    from app.oadev.workitems import TASK_FLOW
    assert "work_state" in TASK_FLOW and "awaiting_approval" in TASK_FLOW
