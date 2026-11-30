# -*- coding: utf-8 -*-
"""OAdev fork — U9: close / reopen / retrospective (A-1), the inbox order (A-2), predecessors and adding
items (B-6), the close-out of a checked parent (B-8), cost in one place (B-9), notice wording (B-10),
member candidates and mention reasons (B-5), and no self-approval of a workflow gate."""

from sqlalchemy import select

from app.models import ApprovalRequest, Channel
from app.oadev import inbox as ib

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify
from tests.test_oadev_inbox import _data
from tests.test_oadev_reminders import BRIEF, _events_for, _setup
from tests.test_oadev_tasks import _task, _tact
from tests.test_oadev_workflows import _assign, _get, _start, _task_of, _wf


def _say(client, ws, content, by="adam", channel=BRIEF):
    return client.post("/v1/events", json={"type": "workspace.message.posted", "source": f"human:{by}",
                                           "target": f"channel/{channel}", "network": ws["id"],
                                           "payload": {"content": content, "message_type": "chat",
                                                       "sender_email": f"{by}@acme.test"}},
                       headers=_bearer(by, ws))


class TestClose:
    def test_close_is_read_only_out_of_lists_and_reopen_restores(self, client, workspace, db, people):
        ws = workspace
        pid, alpha_mid, mia_mid = _setup(client, ws)
        adam, mia = _bearer("adam", ws), _bearer("mia", ws)
        t = _task(client, ws, adam, pid, mia_mid, title="途中の作業").json()["data"]["task"]["id"]
        assert _say(client, ws, "閉じる前").status_code == 200
        assert client.post(f"/v1/projects/{pid}/close", json={"network": ws["id"]}, headers=mia).status_code == 403
        r = client.post(f"/v1/projects/{pid}/close", json={"network": ws["id"], "note": "目的を達した"}, headers=adam)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["open_tasks"] == 1                   # a warning only: it still closes
        db.expire_all()
        assert db.execute(select(Channel.status).where(Channel.name == BRIEF)).scalar_one() == "archived"
        assert _say(client, ws, "閉じた後").status_code != 200            # read-only for people
        assert _task(client, ws, adam, pid, mia_mid, title="新しい作業").status_code == 409
        names, blocked = _detail(client, ws, "mia", pid, t)
        assert not names and ("accept", "project_closed") in blocked
        ov = client.get("/v1/oadev/overview", params={"network": ws["id"]}, headers=adam).json()["data"]["rows"]
        assert pid not in [x["project_id"] for x in ov]
        ov = client.get("/v1/oadev/overview", params={"network": ws["id"], "include_closed": "true"}, headers=adam).json()["data"]["rows"]
        assert next(x for x in ov if x["project_id"] == pid)["status"] == "archived"
        items = client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=mia).json()["data"]["items"]
        assert not [i for i in items if i["ref"].get("project_id") == pid and i["kind"] != "notice"]
        assert any(i["notice"] == "oadev_project_closed" for i in items if i["kind"] == "notice")   # N2
        rr = client.get(f"/v1/projects/{pid}/retrospective", params={"network": ws["id"]}, headers=adam)
        assert rr.status_code == 200, rr.text
        retro = rr.json()["data"]
        assert retro["period"]["closed"] is True and retro["period"]["note"] == "目的を達した"
        assert retro["tasks"]["total"] == 1 and retro["memo"] is None
        assert "project.close" in retro["audit"]["by_action"]
        doc = client.post(f"/v1/projects/{pid}/docs", json={"network": ws["id"], "kind": "reference", "title": "振り返り",
                                                            "body": "よかったこと", "tags": [retro["memo_tag"]]}, headers=adam)
        assert doc.status_code == 200, doc.text
        retro = client.get(f"/v1/projects/{pid}/retrospective", params={"network": ws["id"]}, headers=adam).json()["data"]
        assert retro["memo"]["body"] == "よかったこと" and retro["memo"]["version"] == 1
        assert client.post(f"/v1/projects/{pid}/reopen", json={"network": ws["id"]}, headers=adam).status_code == 200
        db.expire_all()
        assert db.execute(select(Channel.status).where(Channel.name == BRIEF)).scalar_one() == "active"
        assert _say(client, ws, "再開した").status_code == 200


def _detail(client, ws, who, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}?network={ws['id']}", headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return {a["name"] for a in d["actions"]}, {(b["name"], b["reason_code"]) for b in d["blocked"]}


def test_inbox_order_is_fixed_by_kind():
    rows = [{"id": "s", "kind": "stall", "waiting_since": "2026-01-01"},
            {"id": "m", "kind": "mention", "waiting_since": "2026-01-02"},
            {"id": "a2", "kind": "approval", "waiting_since": "2026-01-05"},
            {"id": "v", "kind": "verification", "waiting_since": "2026-01-03"},
            {"id": "c", "kind": "acceptance", "waiting_since": "2026-01-01"},
            {"id": "f", "kind": "final_check", "waiting_since": "2026-01-09"},
            {"id": "a1", "kind": "approval", "waiting_since": "2026-01-04"}]
    assert [r["id"] for r in sorted(rows, key=ib.sort_key)] == ["a1", "a2", "f", "v", "c", "m", "s"]


class TestPredecessors:
    def test_after_is_validated_holds_start_and_items_can_be_added(self, client, workspace, db, people):
        ws = workspace
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
        alpha, beta, bit, adam = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit"), _bearer("adam", ws)
        cyc = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid, "after": ["b"]},
                                                          {"key": "b", "title": "B", "member_id": beta_mid, "after": ["a"]}])
        assert cyc.status_code == 400 and "cycle" in cyc.json()["message"]
        assert _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid,
                                                            "after": ["z"]}]).status_code == 400
        d = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid},
                                                        {"key": "b", "title": "B", "member_id": beta_mid, "after": ["a"]}]
                       ).json()["data"]["decomposition"]
        client.post(f"/v1/oadev/decompositions/{d['id']}/confirm", json={"network": ws["id"]}, headers=bit)
        plan = _plan(client, ws, pid, parent)
        a, b = _item(plan, "a"), _item(plan, "b")
        assert b["after"] == ["a"] and b["waiting_on"] == ["a"]
        assert _tact(client, ws, beta, pid, b["task"]["id"], "accept").status_code == 200
        r = _tact(client, ws, beta, pid, b["task"]["id"], "start")
        assert r.status_code == 409 and "predecessor" in r.json()["message"]
        r = client.get(f"/v1/projects/{pid}/tasks/{b['task']['id']}?network={ws['id']}", headers=beta).json()["data"]
        assert {"name": "start", "reason_code": "predecessor_open"} in r["blocked"]
        _finish(client, ws, alpha, pid, a["task"]["id"])
        _plan(client, ws, pid, parent)
        assert _verify(client, ws, adam, pid, a["task"]["id"], "accepted").status_code == 200
        assert _tact(client, ws, beta, pid, b["task"]["id"], "start").status_code == 200
        # adding an item: supersede, adopting every item (settled ones keep their task and state)
        r = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid},
                                                        {"key": "b", "title": "B", "member_id": beta_mid, "after": ["a"]},
                                                        {"key": "c", "title": "C", "member_id": beta_mid, "after": ["b"]}],
                       supersede=True, adopt=["a", "b"])
        assert r.status_code == 200, r.text
        client.post(f"/v1/oadev/decompositions/{r.json()['data']['decomposition']['id']}/confirm",
                    json={"network": ws["id"]}, headers=bit)
        plan = _plan(client, ws, pid, parent)
        assert _item(plan, "a")["status"] == "accepted" and _item(plan, "a")["task"]["id"] == a["task"]["id"]
        assert _item(plan, "b")["task"]["id"] == b["task"]["id"]
        assert _item(plan, "c")["waiting_on"] == ["b"]


class TestCloseOut:
    def test_requester_can_complete_a_checked_parent_and_gets_told(self, client, workspace, db, people):
        ws = workspace
        _join(client, ws, "bit")
        pid, alpha_mid, _ = _setup(client, ws)
        adam, alpha = _bearer("adam", ws), _agent(ws)
        parent = _task(client, ws, adam, pid, alpha_mid, title="人の親").json()["data"]["task"]["id"]
        _tact(client, ws, alpha, pid, parent, "accept")
        d = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid}]).json()["data"]["decomposition"]
        tid = d["items"][0]["task"]["id"]
        _finish(client, ws, alpha, pid, tid, start_from="accepted")
        _plan(client, ws, pid, parent)
        assert _verify(client, ws, adam, pid, tid, "accepted").status_code == 200
        _tact(client, ws, alpha, pid, parent, "start")
        assert _tact(client, ws, adam, pid, parent, "complete").status_code == 403   # not before the final check
        aid = _plan(client, ws, pid, parent)["current"]["final_check"]["approval_id"]
        assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=adam).status_code == 200
        _plan(client, ws, pid, parent)
        names, _ = _detail(client, ws, "adam", pid, parent)
        assert "complete" in names                                                     # the requester's 「完了にする」
        r = client.get(f"/v1/projects/{pid}/tasks/{parent}?network={ws['id']}", headers=adam).json()["data"]
        assert r["next"]["action"] == "complete" and r["next"]["ready"] is True
        kinds = [e["metadata"]["oadev"].get("kind") for e in _events_for(client, ws, "agent-alpha")]
        assert "final_check_passed" in kinds
        r = _tact(client, ws, adam, pid, parent, "complete")
        assert r.status_code == 200 and r.json()["data"]["state"] == "親タスクは完了しました。"


def test_notice_states_the_flow_and_completion_reports_the_state(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    alpha = _agent(ws)
    t = _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="単発").json()["data"]["task"]["id"]
    texts = [e["payload"]["content"] for e in _events_for(client, ws, "agent-alpha")]
    assert any("期待する流れ" in x and "deliverable" in x for x in texts)
    for a in ("accept", "start"):
        _tact(client, ws, alpha, pid, t, a)
    r = _tact(client, ws, alpha, pid, t, "complete")
    assert r.json()["data"]["state"] == "タスクは完了しました。"


def test_gate_is_not_approved_by_the_steps_own_assignee(client, workspace, db, people):
    ws = workspace
    pid, _, mia_mid = _setup(client, ws)
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    _assign(client, ws, pid, "design", mia_mid)
    wf = _wf(client, ws, adam, pid, steps=[{"key": "d", "phase": "design", "title": "設計", "requires_approval": True}]).json()["data"]["workflow"]
    rid = _start(client, ws, adam, wf["id"]).json()["data"]["run"]["id"]
    tid = _task_of(_get(client, ws, rid), "d")
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, mia, pid, tid, a).status_code == 200
    run = _get(client, ws, rid)
    aid = next(s for s in run["steps"] if s["key"] == "d")["state"]["approval"]["id"]
    names, blocked = _detail(client, ws, "mia", pid, tid)
    assert "approve_gate" not in names and ("approve_gate", "self_gate") in blocked
    r = client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=mia)
    assert r.status_code == 403 and "own assignee" in r.json()["message"]
    assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=adam).status_code == 200
    db.expire_all()
    assert db.get(ApprovalRequest, aid).status == "approved"


def test_candidates_and_mention_reasons(client, workspace, db, people):
    ws = workspace
    _join(client, ws, "agent-beta")
    pid, _, _ = _setup(client, ws)
    from app.models import WorkspaceMember
    # adam owns it, so it is his to offer (personal agents of others are not candidates: Kie 2026-11-29)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-beta").values(status="offline", owner_email="adam@acme.test"))
    db.commit()
    adam = _bearer("adam", ws)
    c = client.get(f"/v1/projects/{pid}/member-candidates", params={"network": ws["id"]}, headers=adam).json()["data"]
    people_in = {p["ref"]: p["in_project"] for p in c["people"]}
    assert people_in["mia@acme.test"] is True and people_in["vic@acme.test"] is False
    agents = {a["ref"]: a for a in c["agents"]}
    assert agents["agent-alpha"]["in_project"] is True and agents["agent-beta"]["in_project"] is False
    assert agents["agent-beta"]["connected"] is False
    p = client.get("/v1/oadev/routing/preview", params={"network": ws["id"], "channel": BRIEF,
                                                        "content": "@agent-beta 見て @nobody-here と mia@acme.test"},
                   headers=adam).json()["data"]
    assert p["offline"] == ["agent-beta"] and p["unknown"] == ["nobody-here"]


def test_next_workflow_step_reaches_the_inbox_without_opening_the_run(client, workspace, db, people):
    ws = workspace
    pid, _, mia_mid = _setup(client, ws)
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    for phase in ("design", "implementation"):
        _assign(client, ws, pid, phase, mia_mid)
    wf = _wf(client, ws, adam, pid, steps=[{"key": "d", "phase": "design", "title": "設計"},
                                           {"key": "i", "phase": "implementation", "title": "実装"}]).json()["data"]["workflow"]
    rid = _start(client, ws, adam, wf["id"]).json()["data"]["run"]["id"]
    tid = _task_of(_get(client, ws, rid), "d")
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, mia, pid, tid, a).status_code == 200
    items = _data(client, ws, "mia")["items"]          # nobody opened the run
    assert any(i["kind"] == "acceptance" and "実装" in i["summary"]["what"] for i in items), [i["summary"]["what"] for i in items]


def test_retrospective_with_an_agent_on_a_phase(client, workspace, db, people):
    """U9 fix: the phase table reads the agent's workspace row (the trial answered 500 on 2026-11-28)."""
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    _assign(client, ws, pid, "research", alpha_mid)
    _assign(client, ws, pid, "design", mia_mid)
    r = client.get(f"/v1/projects/{pid}/retrospective", params={"network": ws["id"]}, headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    phases = {p["phase"]: p for p in r.json()["data"]["phases"]}
    assert phases["research"]["assignee"]["ref"] == "agent-alpha" and phases["design"]["assignee"]["ref"] == "mia@acme.test"
