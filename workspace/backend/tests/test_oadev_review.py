# -*- coding: utf-8 -*-
"""OAdev fork — the task detail says what the current turn asks to check, and shows it (Kie 2026-12-01).

Opening the highlighted card should tell the approver what is being approved (which workflow step, whose work)
and give the things to look at, next to the approve / reject buttons. Other checks follow the same shape."""
from tests.test_visibility import _bearer, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _tact
from tests.test_oadev_workflows import _get, _start, _task_of, _wf


def _detail(client, ws, who, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}", params={"network": ws["id"]}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_a_gate_says_which_step_whose_work_and_where_to_look(client, workspace, db, people):
    ws = workspace
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "確認の中身", "create_channels": True}, headers=_tok(ws))
    pid = r.json()["data"]["id"]
    mid = _add_member(client, ws, pid, "agent", "agent-alpha")
    client.post(f"/v1/projects/{pid}/assignments", json={"network": ws["id"], "phase": "research", "member_id": mid},
                headers=_tok(ws))
    adam = _bearer("adam", ws)
    wf = _wf(client, ws, adam, pid, name="E2E 実地の流れ", steps=[{"key": "review", "phase": "research", "title": "レビュー",
                                                                 "requires_approval": True}])
    wf = wf.json()["data"]["workflow"]
    rid = _start(client, ws, adam, wf["id"]).json()["data"]["run"]["id"]
    tid = _task_of(_get(client, ws, rid), "review")
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _agent(ws), pid, tid, a).status_code == 200, a
    _get(client, ws, rid)                                   # the gate opens

    d = _detail(client, ws, "adam", pid, tid)
    rv = d["review"]
    assert rv["kind"] == "gate" and rv["action"] == "approve_gate" and rv["mine"] is True, rv
    assert rv["run"]["id"] == rid and rv["run"]["step"] == "review", rv
    assert "review" in rv["what"] and "の承認" in rv["what"], rv["what"]
    assert rv["work_by"], rv                                 # whose work is being approved
    assert rv["approval_id"] == d["gate"]["approval_id"]
    assert "report" in rv                                    # the work's latest account (None when there is none)
    assert rv["report"] is None or "Approval" not in rv["report"]["text"], rv["report"]   # never the request itself
    names = {a["name"] for a in d["actions"]}
    assert {"approve_gate", "reject_gate"} <= names, names   # and the buttons are right there


def test_accepting_a_request_is_a_check_too_and_a_plain_turn_is_not(client, workspace, db, people):
    ws = workspace
    pid, _, mia_mid = _setup(client, ws)
    r = client.post(f"/v1/projects/{pid}/tasks", json={"network": ws["id"], "title": "受けてほしい", "member_id": mia_mid},
                    headers=_bearer("adam", ws))
    tid = r.json()["data"]["task"]["id"]
    rv = _detail(client, ws, "mia", pid, tid)["review"]
    assert rv["kind"] == "accept" and rv["mine"] is True and rv["what"] == "依頼の受諾", rv
    mia = _bearer("mia", ws)
    assert _tact(client, ws, mia, pid, tid, "accept").status_code == 200
    assert _detail(client, ws, "mia", pid, tid)["review"] is None   # starting the work is not a check


def test_a_plan_waiting_for_approval_says_which_plan_and_who_proposed_it(client, workspace, db, people):
    from tests.test_oadev_decomposition import _decompose, _parent
    ws = workspace
    pid, parent, _, beta_mid, _ = _parent(client, ws, db)
    r = _decompose(client, ws, _agent(ws), pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                   confirmation="person")
    plan = r.json()["data"]["decomposition"]
    rv = _detail(client, ws, "adam", pid, parent)["review"]
    assert rv["kind"] == "plan" and rv["action"] == "approve_plan" and rv["mine"] is True, rv
    assert rv["what"] == f"計画 v{plan['version']} の承認", rv["what"]
    assert rv["plan"]["id"] == plan["id"] and rv["plan"]["proposed_by"], rv["plan"]
    assert rv["approval_id"] == plan["approval"]["id"]
