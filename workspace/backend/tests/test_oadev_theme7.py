# -*- coding: utf-8 -*-
"""OAdev fork — theme 7 of usability test 2 (2026-11-30): a task's "whose turn" (next) puts an approver's turn
first. Gemini's case: a plan v1 proposed while the parent is only accepted said 「…の番: 着手する」 next to the
button 「計画を承認する」. A plan waiting for approval, a final check and a workflow gate are the approver's turn,
whatever the task's own status, and named as the button that does it."""

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify


def _next(client, ws, headers, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}?network={ws['id']}", headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return d["next"], {a["name"] for a in d["actions"]}, d["task"]["status"]


def test_a_plan_waiting_for_approval_is_the_approvers_turn_even_before_start(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)     # alpha accepted the parent, not started
    adam = _bearer("adam", ws)
    # the assignee (alpha) proposes it; a person (adam) approves it — nobody approves their own plan (N1)
    r = _decompose(client, ws, _agent(ws), pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                   confirmation="person")
    assert r.status_code == 200, r.text
    nxt, actions, status = _next(client, ws, adam, pid, parent)
    assert status == "accepted"
    assert nxt["actor"] == "approver" and nxt["action"] == "approve_plan", nxt      # was: alpha の番: 着手する
    assert "approve_plan" in actions                                               # the button and the line agree
    # the assignee sees the same turn (it is not theirs to start yet)
    nxt_alpha, _, _ = _next(client, ws, _agent(ws), pid, parent)
    assert nxt_alpha["action"] == "approve_plan"
    # once approved, the task's own next step comes back
    aid = r.json()["data"]["decomposition"]["approval"]["id"]
    assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=adam).status_code == 200
    nxt, _, _ = _next(client, ws, adam, pid, parent)
    assert nxt["action"] == "start" and nxt["actor"] == "agent-alpha", nxt


def test_an_agent_confirmed_plan_is_the_requesters_turn(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    r = _decompose(client, ws, _agent(ws), pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}])
    assert r.status_code == 200, r.text
    nxt, _, status = _next(client, ws, _tok(ws), pid, parent)
    assert status == "accepted" and nxt["actor"] == "requester" and nxt["action"] == "confirm_plan", nxt


def test_a_pending_final_check_by_a_person_is_the_approvers_turn(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit")
    r = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                   final_check="person")
    assert r.status_code == 200, r.text
    did = r.json()["data"]["decomposition"]["id"]
    assert client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"]},
                       headers=bit).status_code == 200
    child = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, beta, pid, child)
    assert _verify(client, ws, alpha, pid, child, "accepted").status_code == 200
    nxt, _, status = _next(client, ws, _bearer("adam", ws), pid, parent)
    assert nxt["actor"] == "approver" and nxt["action"] == "approve_final", (status, nxt)
