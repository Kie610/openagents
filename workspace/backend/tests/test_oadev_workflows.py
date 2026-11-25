# -*- coding: utf-8 -*-
"""OAdev fork — prototype 7: workflows on prototype-4 tasks, approval gates on
upstream `approvals` (people only), lazy sync, returns, skip, waiting for an
assignee, policy floor / block, turn-gate, reminders, and audit for every
workflow route."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import ApprovalRequest, NotificationRecord
from app.oadev.models import AuditLog, OadevWorkflowStep, ProjectTask

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_audit import WORKFLOW_EXPECTED
from tests.test_oadev_reminders import BRIEF, _events_for, _run, _setup
from tests.test_oadev_tasks import _tact


STEPS = [
    {"key": "design", "phase": "design", "title": "設計"},
    {"key": "impl", "phase": "implementation", "title": "実装"},
    {"key": "test", "phase": "test", "title": "テスト", "requires_approval": True, "approval_floor": "admin"},
]


def _assign(client, ws, pid, phase, mid):
    r = client.post(f"/v1/projects/{pid}/assignments", json={"network": ws["id"], "phase": phase, "member_id": mid},
                    headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text


def _wf(client, ws, headers, pid, steps=STEPS, **extra):
    return client.post(f"/v1/projects/{pid}/workflows",
                       json={"network": ws["id"], "name": "開発の流れ", "steps": steps, **extra}, headers=headers)


def _start(client, ws, headers, wid, **extra):
    return client.post(f"/v1/oadev/workflows/{wid}/runs", json={"network": ws["id"], **extra}, headers=headers)


def _get(client, ws, rid, headers=None):
    r = client.get(f"/v1/oadev/workflow-runs/{rid}?network={ws['id']}", headers=headers or _tok(ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]["run"]


def _post(client, ws, rid, verb, headers, **body):
    return client.post(f"/v1/oadev/workflow-runs/{rid}/{verb}", json={"network": ws["id"], **body}, headers=headers)


def _task_of(run, key):
    st = next(s for s in run["steps"] if s["key"] == key)["state"]
    return st["task"]["id"] if st and st["task"] else None


def _finish_task(client, ws, pid, tid, agent):
    for a in ("accept", "start", "complete"):
        r = _tact(client, ws, agent, pid, tid, a)
        assert r.status_code == 200, (a, r.text)


def _ready(client, workspace, steps=STEPS, **extra):
    """Project with alpha assigned to design / implementation / test, and a definition."""
    _join(client, workspace, "bit")
    pid, alpha_mid, mia_mid = _setup(client, workspace)
    for phase in ("design", "implementation", "test"):
        _assign(client, workspace, pid, phase, alpha_mid)
    r = _wf(client, workspace, _bearer("adam", workspace), pid, steps=steps, **extra)
    assert r.status_code == 200, r.text
    return pid, alpha_mid, mia_mid, r.json()["data"]["workflow"]


def _audit_actions(db, run_id=None):
    db.expire_all()
    q = select(AuditLog.action)
    if run_id:
        q = q.where(AuditLog.target_id == run_id)
    return [a for (a,) in db.execute(q.order_by(AuditLog.created_at, AuditLog.id)).all()]


class TestDefinitions:
    def test_rights_validation_versions(self, client, workspace, people):
        _join(client, workspace, "bit")
        pid, _, _ = _setup(client, workspace)
        assert _wf(client, workspace, _bearer("mia", workspace), pid).status_code == 403   # member, not owner
        assert _wf(client, workspace, _agent(workspace), pid).status_code == 403            # agent
        assert _wf(client, workspace, _tok(workspace), pid).status_code == 403              # machine
        assert _wf(client, workspace, _agent(workspace, "bit"), pid).status_code == 200     # proxy
        adam = _bearer("adam", workspace)
        assert _wf(client, workspace, adam, pid, steps=[{"key": "a", "phase": "deploy"}]).status_code == 400
        assert _wf(client, workspace, adam, pid, steps=[{"key": "a", "phase": "test"}, {"key": "a", "phase": "test"}]).status_code == 400
        assert _wf(client, workspace, adam, pid, steps=[{"key": "a", "phase": "test", "approval_floor": "boss"}]).status_code == 400
        assert _wf(client, workspace, adam, pid, steps=[]).status_code == 400
        wid = _wf(client, workspace, adam, pid).json()["data"]["workflow"]["id"]
        url = f"/v1/oadev/workflows/{wid}"
        r = client.put(url, json={"network": workspace["id"], "expected_version": 1, "steps": STEPS[:2]}, headers=adam)
        assert r.status_code == 200 and r.json()["data"]["workflow"]["version"] == 2
        assert client.put(url, json={"network": workspace["id"], "expected_version": 1, "name": "x"}, headers=adam).status_code == 409
        assert client.get(f"{url}?network={workspace['id']}", headers=_agent(workspace)).status_code == 200
        assert client.delete(f"{url}?network={workspace['id']}", headers=adam).json()["data"]["workflow"]["status"] == "archived"
        assert _start(client, workspace, adam, wid).status_code == 409


class TestRun:
    def test_full_flow_with_gate_decided_by_a_person(self, client, workspace, db, people):
        pid, alpha_mid, _, wf = _ready(client, workspace)
        adam, alpha, bit = _bearer("adam", workspace), _agent(workspace), _agent(workspace, "bit")
        assert _start(client, workspace, alpha, wf["id"]).status_code == 403  # agents cannot start runs
        r = _start(client, workspace, adam, wf["id"])
        assert r.status_code == 200, r.text
        run = r.json()["data"]["run"]
        rid = run["id"]
        assert run["status"] == "running" and run["current_step"] == "design" and run["channel"] == BRIEF
        assert run["snapshot"]["steps"][0]["key"] == "design"
        t1 = _task_of(run, "design")
        assert t1 and db.get(ProjectTask, t1).status == "requested"
        notices = [e for e in _events_for(client, workspace, "agent-alpha") if e["metadata"]["oadev"].get("run_id") == rid]
        assert notices and notices[-1]["metadata"]["oadev"]["task_id"] == t1

        assert _post(client, workspace, rid, "advance", adam).status_code == 409    # task not done: no skipping work
        assert _post(client, workspace, rid, "advance", _agent(workspace, "agent-beta")).status_code == 403
        _finish_task(client, workspace, pid, t1, alpha)
        run = _get(client, workspace, rid)                                          # lazy sync on read
        assert run["current_step"] == "impl"
        t2 = _task_of(run, "impl")
        _finish_task(client, workspace, pid, t2, alpha)
        r = _post(client, workspace, rid, "advance", alpha)                         # the assignee may advance
        assert r.status_code == 200 and r.json()["data"]["run"]["current_step"] == "test"
        t3 = _task_of(r.json()["data"]["run"], "test")
        _finish_task(client, workspace, pid, t3, alpha)

        run = _get(client, workspace, rid)
        assert run["status"] == "waiting_approval"
        appr = next(s for s in run["steps"] if s["key"] == "test")["state"]["approval"]
        a = db.get(ApprovalRequest, appr["id"])
        # no saved policy would mean "allow" upstream; the step still stops (Q3), floor admin
        assert a.status == "pending" and a.required_role == "admin" and a.requested_by == "agent-alpha"
        r = _post(client, workspace, rid, "advance", adam)
        assert r.status_code == 409 and "approval" in r.json()["message"].lower()
        assert _post(client, workspace, rid, "steps/test/skip", adam, reason="急ぎ").status_code == 409
        gate = client.get(f"/v1/oadev/turn-gate?network={workspace['id']}&channel={BRIEF}&agent=agent-alpha",
                          headers=alpha).json()["data"]
        assert gate["allowed"] is False and gate["reasons"][0]["approval_id"] == a.id and gate["enforced"] is False
        assert client.get(f"/v1/oadev/turn-gate?network={workspace['id']}&channel={BRIEF}&agent=bit",
                          headers=bit).json()["data"]["allowed"] is True

        approve = lambda h: client.post(f"/v1/approvals/{a.id}/approve", json={"network": workspace["id"]}, headers=h)  # noqa: E731
        assert approve(bit).status_code == 403                       # agents never decide (Q1)
        assert approve(alpha).status_code == 403
        assert approve(_bearer("mia", workspace)).status_code == 403  # member < admin floor
        assert approve(adam).status_code == 200

        gate = client.get(f"/v1/oadev/turn-gate?network={workspace['id']}&channel={BRIEF}&agent=agent-alpha",
                          headers=alpha).json()["data"]
        assert gate["allowed"] is True                                # the decision lifts the gate at once
        run = _get(client, workspace, rid)
        assert run["status"] == "completed" and run["finished_at"]
        acts = _audit_actions(db, rid)
        for want in ("workflow.run.start", "workflow.step.activate", "workflow.step.done",
                     "workflow.step.waiting_approval", "workflow.run.complete"):
            assert want in acts, want
        synced = db.execute(select(AuditLog).where(AuditLog.action == "approval.synced")).scalars().one()
        assert synced.diff["status"] == ["pending", "approved"] and synced.diff["resolved_by"][1] == "adam@acme.test"
        assert synced.actor_label == "system:workflow"  # the sync trigger is not the decider

    def test_rejection_returns_and_max_returns_fails(self, client, workspace, db, people):
        steps = [{"key": "review", "phase": "test", "requires_approval": True}]
        pid, _, _, wf = _ready(client, workspace, steps=steps, max_returns=1)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
        for attempt in (1, 2):
            run = _get(client, workspace, rid)
            _finish_task(client, workspace, pid, _task_of(run, "review"), alpha)
            run = _get(client, workspace, rid)
            aid = next(s for s in run["steps"] if s["key"] == "review")["state"]["approval"]["id"]
            r = client.post(f"/v1/approvals/{aid}/reject", json={"network": workspace["id"], "note": "やり直し"}, headers=adam)
            assert r.status_code == 200, r.text
            run = _get(client, workspace, rid)
            if attempt == 1:
                assert run["status"] == "running" and run["return_count"] == 1
                assert [x["attempt"] for x in run["attempts"]] == [1, 2]
                assert run["attempts"][0]["status"] == "returned"
                assert run["attempts"][1]["task"]["id"] != run["attempts"][0]["task"]["id"]  # a new task
        assert run["status"] == "failed"

    def test_policy_floor_and_block(self, client, workspace, db, people):
        steps = [{"key": "s", "phase": "test", "requires_approval": True}]
        pid, _, _, wf = _ready(client, workspace, steps=steps)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        r = client.put("/v1/approval-policy", json={"network": workspace["id"], "rules": [{"kind": "other", "policy": "owner"}]},
                       headers=adam)
        assert r.status_code == 200, r.text
        rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
        _finish_task(client, workspace, pid, _task_of(_get(client, workspace, rid), "s"), alpha)
        aid = next(s for s in _get(client, workspace, rid)["steps"] if s["key"] == "s")["state"]["approval"]["id"]
        assert db.get(ApprovalRequest, aid).required_role == "owner"  # policy stronger than the floor
        client.put("/v1/approval-policy", json={"network": workspace["id"], "rules": [{"kind": "other", "policy": "block"}]},
                   headers=adam)
        rid2 = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
        _finish_task(client, workspace, pid, _task_of(_get(client, workspace, rid2), "s"), alpha)
        run = _get(client, workspace, rid2)
        assert run["return_count"] == 1 and run["attempts"][0]["approval"]["status"] == "rejected"

    def test_waiting_assignee_return_skip_abort(self, client, workspace, db, people):
        steps = [{"key": "research", "phase": "research"}, {"key": "design", "phase": "design"},
                 {"key": "impl", "phase": "implementation"}]
        pid, alpha_mid, _, wf = _ready(client, workspace, steps=steps)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        run = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]
        rid = run["id"]
        assert run["status"] == "waiting_assignee" and _task_of(run, "research") is None
        r = _post(client, workspace, rid, "advance", adam)
        assert r.status_code == 409
        _assign(client, workspace, pid, "research", alpha_mid)
        r = _post(client, workspace, rid, "advance", adam)
        assert r.status_code == 200 and r.json()["data"]["run"]["status"] == "running"
        assert _post(client, workspace, rid, "steps/research/skip", adam).status_code == 400          # reason required
        assert _post(client, workspace, rid, "steps/design/skip", adam, reason="x").status_code == 400  # not current
        assert _post(client, workspace, rid, "steps/research/skip", alpha, reason="x").status_code == 403
        r = _post(client, workspace, rid, "steps/research/skip", adam, reason="調査は済んでいる")
        assert r.status_code == 200 and r.json()["data"]["run"]["current_step"] == "design"
        assert _post(client, workspace, rid, "return", adam, to_step="impl", reason="x").status_code == 400  # future
        r = _post(client, workspace, rid, "return", adam, to_step="research", reason="前提が変わった")
        assert r.status_code == 200
        run = r.json()["data"]["run"]
        assert run["current_step"] == "research" and run["return_count"] == 1
        assert [(x["step_key"], x["attempt"], x["status"]) for x in run["attempts"]] == [
            ("research", 1, "skipped"), ("design", 1, "returned"), ("research", 2, "active")]
        r = _post(client, workspace, rid, "abort", adam, reason="中止")
        assert r.status_code == 200 and r.json()["data"]["run"]["status"] == "aborted"
        assert _post(client, workspace, rid, "advance", adam).status_code == 409


def test_approval_reminder_goes_to_people(client, workspace, db, people):
    steps = [{"key": "s", "phase": "test", "requires_approval": True}]
    pid, _, _, wf = _ready(client, workspace, steps=steps)
    adam, alpha = _bearer("adam", workspace), _agent(workspace)
    rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
    _finish_task(client, workspace, pid, _task_of(_get(client, workspace, rid), "s"), alpha)
    aid = next(s for s in _get(client, workspace, rid)["steps"] if s["key"] == "s")["state"]["approval"]["id"]
    before = db.query(NotificationRecord).filter_by(action_ref=aid).count()
    a = db.get(ApprovalRequest, aid)
    a.created_at = datetime.now(timezone.utc) - timedelta(hours=25)
    db.commit()
    acts = [x for x in _run(client, workspace) if x.get("kind") == "workflow"]
    assert [x["step"] for x in acts] == ["approval_reminder"] and acts[0]["notified"] >= 1
    assert db.query(NotificationRecord).filter_by(action_ref=aid).count() > before
    assert db.query(OadevWorkflowStep).filter_by(approval_id=aid).one().remind_count == 1
    assert [x for x in _run(client, workspace) if x.get("kind") == "workflow"] == []  # not due again yet
    assert "approval.reminded" in _audit_actions(db)


def test_every_workflow_route_writes_audit(client, workspace, db, people):
    """Prototype-6 coverage, continued: each workflow route's success adds its action."""
    steps = [{"key": "a", "phase": "design"}, {"key": "b", "phase": "implementation"}, {"key": "c", "phase": "test"}]
    pid, _, _, wf = _ready(client, workspace, steps=steps)
    adam, alpha = _bearer("adam", workspace), _agent(workspace)
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert WORKFLOW_EXPECTED[key] in _audit_actions(db)[check.seen:], key
        check.seen = len(_audit_actions(db))
        hit.add(key)
        return resp.json()["data"]
    check.seen = len(_audit_actions(db))
    assert "workflow.create" in _audit_actions(db)
    hit.add(("POST", "/v1/projects/{project_id}/workflows"))
    check(("PUT", "/v1/oadev/workflows/{wid}"),
          client.put(f"/v1/oadev/workflows/{wf['id']}", json={"network": workspace["id"], "expected_version": 1,
                                                              "description": "d"}, headers=adam))
    rid = check(("POST", "/v1/oadev/workflows/{wid}/runs"), _start(client, workspace, adam, wf["id"]))["run"]["id"]
    _finish_task(client, workspace, pid, _task_of(_get(client, workspace, rid), "a"), alpha)
    check(("POST", "/v1/oadev/workflow-runs/{rid}/advance"), _post(client, workspace, rid, "advance", alpha))
    check(("POST", "/v1/oadev/workflow-runs/{rid}/steps/{key}/skip"),
          _post(client, workspace, rid, "steps/b/skip", adam, reason="r"))
    check(("POST", "/v1/oadev/workflow-runs/{rid}/return"), _post(client, workspace, rid, "return", adam, to_step="a", reason="r"))
    check(("POST", "/v1/oadev/workflow-runs/{rid}/abort"), _post(client, workspace, rid, "abort", adam))
    check(("DELETE", "/v1/oadev/workflows/{wid}"),
          client.delete(f"/v1/oadev/workflows/{wf['id']}?network={workspace['id']}", headers=adam))
    assert hit == set(WORKFLOW_EXPECTED)
