# -*- coding: utf-8 -*-
"""OAdev fork — prototype 9: decomposition of a task (plan → confirmation →
sub-tasks → hand-off verification → parent completion), with the Q1-Q3 rules."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models import ApprovalRequest
from app.oadev.models import (AuditLog, DocReference, OadevDecompositionItem, OadevTaskDecomposition,
                              ProjectTask)

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_audit import DECOMP_EXPECTED
from tests.test_oadev_reminders import _events_for, _run, _setup
from tests.test_oadev_tasks import _task, _tact


def _parent(client, ws, db):
    """Project; bit asks alpha for a parent task; alpha accepts. beta is a member too."""
    _join(client, ws, "bit")
    _join(client, ws, "agent-beta")
    pid, alpha_mid, mia_mid = _setup(client, ws)
    beta_mid = _add_member(client, ws, pid, "agent", "agent-beta")
    t = _task(client, ws, _agent(ws, "bit"), pid, alpha_mid, title="認証まわりを直す", note="要求: A と B").json()["data"]["task"]
    assert _tact(client, ws, _agent(ws), pid, t["id"], "accept").status_code == 200
    return pid, t["id"], alpha_mid, beta_mid, mia_mid


def _decompose(client, ws, headers, pid, tid, items, **extra):
    return client.post(f"/v1/projects/{pid}/tasks/{tid}/decompose", json={"network": ws["id"], "items": items, **extra},
                       headers=headers)


def _plan(client, ws, pid, tid, headers=None):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}/decomposition?network={ws['id']}", headers=headers or _tok(ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _verify(client, ws, headers, pid, tid, result, **extra):
    return client.post(f"/v1/projects/{pid}/tasks/{tid}/verify", json={"network": ws["id"], "result": result, **extra},
                       headers=headers)


def _item(plan, key):
    """plan: a GET decomposition body ({"current": ...}) or a plan itself ({"items": ...})."""
    items = plan["current"]["items"] if "current" in plan else plan["items"]
    return next(i for i in items if i["key"] == key)


def _finish(client, ws, headers, pid, tid, start_from="requested"):
    for a in (["accept"] if start_from == "requested" else []) + ["start", "complete"]:
        r = _tact(client, ws, headers, pid, tid, a)
        assert r.status_code == 200, (a, r.text)


def _actions(db):
    db.expire_all()
    return [a for (a,) in db.execute(select(AuditLog.action).order_by(AuditLog.created_at, AuditLog.id)).all()]


class TestFlow:
    def test_plan_confirm_verify_return_and_complete(self, client, workspace, db, people):
        ws = workspace
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
        alpha, beta, bit, adam = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit"), _bearer("adam", ws)
        doc = client.post(f"/v1/projects/{pid}/docs", json={"network": ws["id"], "kind": "reference", "title": "要点",
                          "body": "蒸留した要点"}, headers=adam).json()["data"]["doc"]["id"]
        tasks_before = db.execute(select(func.count(ProjectTask.id))).scalar_one()
        r = _decompose(client, ws, alpha, pid, parent, [
            {"key": "a", "title": "A を直す", "member_id": alpha_mid, "requirement": "要求 A"},
            {"key": "b", "title": "B を直す", "member_id": beta_mid, "requirement": "要求 B", "input_doc": doc,
             "input_doc_version": 1, "performer_label": "agent-beta/subagent:fixer"},
        ], note="A と B に分ける")
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["confirmation_raised"] is True and d["decomposition"]["confirmation"] == "agent"
        assert d["decomposition"]["status"] == "pending_confirmation"
        assert db.execute(select(func.count(ProjectTask.id))).scalar_one() == tasks_before  # nobody woken yet
        did = d["decomposition"]["id"]
        confirm = lambda h: client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"], "note": "報告を確認"}, headers=h)  # noqa: E731
        assert confirm(alpha).status_code == 403          # the author cannot confirm its own plan
        assert confirm(beta).status_code == 403
        assert confirm(bit).status_code == 200            # the parent's requester confirms
        plan = _plan(client, ws, pid, parent)
        a, b = _item(plan, "a"), _item(plan, "b")
        assert a["task"]["status"] == "requested"   # confirmed by bit, so alpha is asked like anyone else
        assert b["task"]["status"] == "requested" and b["requirement"] == "要求 B"
        assert db.execute(select(DocReference).where(DocReference.from_id == b["task"]["id"],
                                                     DocReference.relation == "handoff_input")).scalars().one().pinned_version == 1
        assert "task" in [e["metadata"]["oadev"]["kind"] for e in _events_for(client, ws, "agent-beta")]

        # the parent is the goal: frozen, not deletable, not completable yet
        assert client.patch(f"/v1/projects/{pid}/tasks/{parent}", json={"network": ws["id"], "title": "x"},
                            headers=adam).status_code == 409
        assert client.delete(f"/v1/projects/{pid}/tasks/{parent}?network={ws['id']}", headers=adam).status_code == 409
        _tact(client, ws, alpha, pid, parent, "start")
        r = _tact(client, ws, alpha, pid, parent, "complete")
        assert r.status_code == 409 and "not settled" in r.json()["message"]

        # b: submitted → returned (note required) → new attempt → accepted with a deliverable
        _finish(client, ws, beta, pid, b["task"]["id"])
        assert _item(_plan(client, ws, pid, parent), "b")["status"] == "submitted"
        assert _verify(client, ws, beta, pid, b["task"]["id"], "accepted").status_code == 403   # own work
        assert _verify(client, ws, alpha, pid, b["task"]["id"], "returned").status_code == 400  # needs a note
        r = _verify(client, ws, alpha, pid, b["task"]["id"], "returned", note="テストが足りない")
        assert r.status_code == 200, r.text
        b2 = _item(r.json()["data"]["decomposition"], "b")
        assert b2["attempt"] == 2 and b2["task"]["id"] != b["task"]["id"] and b2["retry_of_item_id"] == b["id"]
        assert db.get(ProjectTask, b["task"]["id"]).status == "done"                            # history kept
        _finish(client, ws, beta, pid, b2["task"]["id"])
        r = _verify(client, ws, alpha, pid, b2["task"]["id"], "accepted", deliverable_doc=doc)
        assert r.status_code == 200 and _item(r.json()["data"]["decomposition"], "b")["status"] == "accepted"

        # a is alpha's own: alpha cannot verify it, an owner can
        _finish(client, ws, alpha, pid, a["task"]["id"])
        assert _verify(client, ws, alpha, pid, a["task"]["id"], "accepted").status_code == 403
        assert _verify(client, ws, adam, pid, a["task"]["id"], "accepted").status_code == 200
        plan = _plan(client, ws, pid, parent)
        assert plan["current"]["settled"] is True
        assert [x["requirement"] for x in plan["current"]["requirements"]] == ["要求 A", "要求 B"]
        # an agent's parent: the final check follows the plan's level (agent here)
        assert plan["current"]["final_check"] == {**plan["current"]["final_check"], "level": "agent", "status": "pending"}
        assert plan["can_complete"] is False
        r = _tact(client, ws, alpha, pid, parent, "complete")
        assert r.status_code == 409 and "final check" in r.json()["message"]
        fc = lambda h, **b: client.post(f"/v1/oadev/decompositions/{did}/final-check", json={"network": ws["id"], **b}, headers=h)  # noqa: E731
        assert fc(alpha, result="approved").status_code == 403        # the parent's own assignee
        assert fc(bit, result="rejected").status_code == 400          # a rejection needs a note
        assert fc(bit, result="approved", note="要求 A・B とも満たしている").status_code == 200
        assert _tact(client, ws, alpha, pid, parent, "complete").status_code == 200
        acts = _actions(db)
        for want in ("task.decompose.create", "task.decompose.confirm", "task.decompose.submitted",
                     "task.verify.returned", "task.verify.accepted", "task.decompose.settled"):
            assert want in acts, want
        v = client.get(f"/v1/projects/{pid}/tasks/{b2['task']['id']}/verifications?network={ws['id']}", headers=adam).json()["data"]
        assert [(x["attempt"], [y["result"] for y in x["verifications"]]) for x in v["attempts"]] == [(1, ["returned"]), (2, ["accepted"])]

    def test_self_only_plan_needs_no_confirmation(self, client, workspace, db, people):
        pid, parent, alpha_mid, _, _ = _parent(client, workspace, db)
        r = _decompose(client, workspace, _agent(workspace), pid, parent, [
            {"key": "x", "title": "下調べ", "member_id": alpha_mid}, {"key": "y", "title": "まとめ", "member_id": alpha_mid}])
        d = r.json()["data"]
        assert d["confirmation_raised"] is False and d["decomposition"]["status"] == "confirmed"
        assert all(i["task"]["status"] == "accepted" for i in d["decomposition"]["items"])  # self: no notice

    def test_person_confirmation_goes_through_upstream_approvals(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
        adam = _bearer("adam", workspace)
        # proposed by the assignee (alpha); a person decides it (the proposer never approves their own plan, N1)
        r = _decompose(client, workspace, _agent(workspace), pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                       confirmation="person")
        d = r.json()["data"]["decomposition"]
        assert d["status"] == "pending_confirmation" and d["approval"]["status"] == "pending"
        aid = d["approval"]["id"]
        ok = lambda h: client.post(f"/v1/approvals/{aid}/approve", json={"network": workspace["id"]}, headers=h)  # noqa: E731
        assert ok(_agent(workspace, "bit")).status_code == 403
        assert client.post(f"/v1/oadev/decompositions/{d['id']}/confirm", json={"network": workspace["id"]},
                           headers=_agent(workspace, "bit")).status_code == 409   # people decide in Approvals
        assert ok(adam).status_code == 200
        plan = _plan(client, workspace, pid, parent)
        assert plan["current"]["status"] == "confirmed" and _item(plan, "a")["task"] is not None

    def test_agent_reject_needs_a_reason_and_frees_the_parent(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
        did = _decompose(client, workspace, _agent(workspace), pid, parent,
                         [{"key": "a", "title": "A", "member_id": beta_mid}]).json()["data"]["decomposition"]["id"]
        url = f"/v1/oadev/decompositions/{did}/reject"
        assert client.post(url, json={"network": workspace["id"]}, headers=_agent(workspace, "bit")).status_code == 400
        assert client.post(url, json={"network": workspace["id"], "reason": "粒度が粗い"},
                           headers=_agent(workspace, "bit")).status_code == 200
        assert _plan(client, workspace, pid, parent)["current"] is None
        assert client.patch(f"/v1/projects/{pid}/tasks/{parent}", json={"network": workspace["id"], "note": "改"},
                            headers=_bearer("adam", workspace)).status_code == 200  # no live plan: not frozen


class TestPlanChanges:
    def test_supersede_requires_adopt_or_cancel(self, client, workspace, db, people):
        pid, parent, alpha_mid, _, _ = _parent(client, workspace, db)
        alpha = _agent(workspace)
        v1 = _decompose(client, workspace, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid},
                                                                {"key": "b", "title": "B", "member_id": alpha_mid}])
        a_task = _item(v1.json()["data"]["decomposition"], "a")["task"]["id"]
        assert _decompose(client, workspace, alpha, pid, parent, [{"key": "c", "title": "C", "member_id": alpha_mid}]).status_code == 409
        assert _decompose(client, workspace, alpha, pid, parent, [{"key": "c", "title": "C", "member_id": alpha_mid}],
                          supersede=True).status_code == 409   # a and b unaccounted for
        r = _decompose(client, workspace, alpha, pid, parent,
                       [{"key": "a", "title": "A", "member_id": alpha_mid}, {"key": "c", "title": "C", "member_id": alpha_mid}],
                       supersede=True, adopt=["a"], cancel=["b"])
        assert r.status_code == 200, r.text
        plan = _plan(client, workspace, pid, parent)
        assert plan["current"]["version"] == 2 and _item(plan, "a")["task"]["id"] == a_task
        assert [h["status"] for h in plan["history"]] == ["superseded", "confirmed"]
        assert "task.decompose.supersede" in _actions(db)

    def test_depth_and_size_limits(self, client, workspace, db, people):
        pid, parent, alpha_mid, _, _ = _parent(client, workspace, db)
        alpha = _agent(workspace)
        level2 = _decompose(client, workspace, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid}]
                            ).json()["data"]["decomposition"]["items"][0]["task"]["id"]
        level3 = _decompose(client, workspace, alpha, pid, level2, [{"key": "a", "title": "A2", "member_id": alpha_mid}]
                            ).json()["data"]["decomposition"]["items"][0]["task"]["id"]
        r = _decompose(client, workspace, alpha, pid, level3, [{"key": "a", "title": "A3", "member_id": alpha_mid}])
        assert r.status_code == 409 and "3 levels" in r.json()["message"]
        assert _plan(client, workspace, pid, level3)["parent"]["depth"] == 3
        many = [{"key": f"k{i}", "title": "t", "member_id": alpha_mid} for i in range(21)]
        t2 = _task(client, workspace, _agent(workspace, "bit"), pid, alpha_mid, title="別件").json()["data"]["task"]["id"]
        _tact(client, workspace, alpha, pid, t2, "accept")
        assert _decompose(client, workspace, alpha, pid, t2, many).status_code == 400

    def test_close_and_exhausted_returns(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
        adam, alpha, beta = _bearer("adam", workspace), _agent(workspace), _agent(workspace, "agent-beta")
        d = _decompose(client, workspace, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                       max_returns=0).json()["data"]["decomposition"]
        tid = d["items"][0]["task"]["id"]
        _finish(client, workspace, beta, pid, tid)
        r = _verify(client, workspace, alpha, pid, tid, "returned", note="違う")
        assert r.status_code == 200 and _item(r.json()["data"]["decomposition"], "a")["attempt"] == 1  # no new attempt
        assert "task.verify.returns_exhausted" in _actions(db)
        url = f"/v1/projects/{pid}/tasks/{parent}/close"
        assert client.post(url, json={"network": workspace["id"], "reason": "x"}, headers=alpha).status_code == 403
        assert client.post(url, json={"network": workspace["id"]}, headers=adam).status_code == 400
        r = client.post(url, json={"network": workspace["id"], "reason": "方針変更で不要"}, headers=adam)
        assert r.status_code == 200 and r.json()["data"]["task"]["status"] == "done"
        assert r.json()["data"]["cancelled_items"] == ["a"]


def test_reminders_skip_waiting_parents_and_chase_verifiers(client, workspace, db, people):
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
    adam, beta = _bearer("adam", workspace), _agent(workspace, "agent-beta")
    tid = _decompose(client, workspace, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}]
                     ).json()["data"]["decomposition"]["items"][0]["task"]["id"]
    p = db.get(ProjectTask, parent)
    p.last_transition_at = datetime.now(timezone.utc) - timedelta(hours=100)
    db.commit()
    _finish(client, workspace, beta, pid, tid)
    _plan(client, workspace, pid, parent)  # sync: submitted
    item = db.execute(select(OadevDecompositionItem).where(OadevDecompositionItem.task_id == tid)).scalars().one()
    item.updated_at = datetime.now(timezone.utc) - timedelta(hours=25)
    db.commit()
    acts = _run(client, workspace)
    assert not [a for a in acts if a.get("task_id") == parent]                   # the parent is not chased
    assert [a["step"] for a in acts if a.get("kind") == "decomposition"] == ["verify_reminder"]
    assert any(e["metadata"]["oadev"].get("kind") == "verify_reminder" for e in _events_for(client, workspace, "agent-alpha"))


def test_every_decomposition_route_writes_audit(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit, adam = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit"), _bearer("adam", ws)
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert DECOMP_EXPECTED[key] in _actions(db)[check.seen:], key
        check.seen = len(_actions(db))
        hit.add(key)
        return resp.json()["data"]
    check.seen = len(_actions(db))
    d = check(("POST", "/v1/projects/{project_id}/tasks/{task_id}/decompose"),
              _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}]))
    did = d["decomposition"]["id"]
    check(("POST", "/v1/oadev/decompositions/{did}/reject"),
          client.post(f"/v1/oadev/decompositions/{did}/reject", json={"network": ws["id"], "reason": "r"}, headers=bit))
    d = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}]).json()["data"]
    check(("POST", "/v1/oadev/decompositions/{did}/confirm"),
          client.post(f"/v1/oadev/decompositions/{d['decomposition']['id']}/confirm", json={"network": ws["id"]}, headers=bit))
    tid = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, beta, pid, tid)
    _plan(client, ws, pid, parent)
    check(("POST", "/v1/projects/{project_id}/tasks/{task_id}/verify"), _verify(client, ws, alpha, pid, tid, "accepted"))
    check(("POST", "/v1/oadev/decompositions/{did}/final-check"),
          client.post(f"/v1/oadev/decompositions/{d['decomposition']['id']}/final-check",
                      json={"network": ws["id"], "result": "approved"}, headers=bit))
    t2 = _task(client, ws, bit, pid, alpha_mid, title="別件").json()["data"]["task"]["id"]
    _tact(client, ws, alpha, pid, t2, "accept")
    _decompose(client, ws, alpha, pid, t2, [{"key": "z", "title": "Z", "member_id": alpha_mid}])
    check(("POST", "/v1/projects/{project_id}/tasks/{task_id}/close"),
          client.post(f"/v1/projects/{pid}/tasks/{t2}/close", json={"network": ws["id"], "reason": "r"}, headers=adam))
    assert hit == set(DECOMP_EXPECTED)


def test_a_decomposed_workflow_step_waits_for_its_sub_tasks(client, workspace, db, people):
    """D4: a step's task may be decomposed; the step (derived from that task) cannot finish
    before the sub-tasks are verified, because the parent cannot complete."""
    from tests.test_oadev_workflows import _get, _ready, _start, _task_of
    steps = [{"key": "s", "phase": "test"}, {"key": "t", "phase": "design"}]
    pid, alpha_mid, _, wf = _ready(client, workspace, steps=steps)
    alpha, adam = _agent(workspace), _bearer("adam", workspace)
    rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
    step_task = _task_of(_get(client, workspace, rid), "s")
    _tact(client, workspace, alpha, pid, step_task, "accept")
    _tact(client, workspace, alpha, pid, step_task, "start")
    sub = _decompose(client, workspace, alpha, pid, step_task, [{"key": "a", "title": "A", "member_id": alpha_mid}]
                     ).json()["data"]["decomposition"]["items"][0]["task"]["id"]
    assert _tact(client, workspace, alpha, pid, step_task, "complete").status_code == 409
    assert _get(client, workspace, rid)["current_step"] == "s"
    _tact(client, workspace, alpha, pid, sub, "start")
    _tact(client, workspace, alpha, pid, sub, "complete")
    _plan(client, workspace, pid, step_task)
    assert _verify(client, workspace, adam, pid, sub, "accepted").status_code == 200
    assert _tact(client, workspace, alpha, pid, step_task, "complete").status_code == 200
    assert _get(client, workspace, rid)["current_step"] == "t"



class TestFinalCheck:
    """§10 (Kie): a parent a person asked for needs a person's final check unless a person waives it."""

    def _person_parent(self, client, ws, db):
        _join(client, ws, "bit")
        _join(client, ws, "agent-beta")
        pid, alpha_mid, _ = _setup(client, ws)
        beta_mid = _add_member(client, ws, pid, "agent", "agent-beta")
        t = _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="人が出した親").json()["data"]["task"]
        _tact(client, ws, _agent(ws), pid, t["id"], "accept")
        return pid, t["id"], alpha_mid, beta_mid

    def test_person_parent_needs_a_person_and_only_a_person_can_waive(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid = self._person_parent(client, workspace, db)
        alpha, adam, bit = _agent(workspace), _bearer("adam", workspace), _agent(workspace, "bit")
        item = [{"key": "a", "title": "A", "member_id": alpha_mid}]
        assert _decompose(client, workspace, alpha, pid, parent, item, final_check="none").status_code == 403
        assert _decompose(client, workspace, alpha, pid, parent, item, final_check="agent").status_code == 400
        d = _decompose(client, workspace, alpha, pid, parent, item).json()["data"]["decomposition"]
        assert d["final_check"]["level"] == "person"
        tid = d["items"][0]["task"]["id"]
        _finish(client, workspace, alpha, pid, tid, start_from="accepted")
        _plan(client, workspace, pid, parent)
        assert _verify(client, workspace, adam, pid, tid, "accepted").status_code == 200
        plan = _plan(client, workspace, pid, parent)
        fc = plan["current"]["final_check"]
        assert fc["status"] == "pending" and fc["approval_id"]
        a = db.get(ApprovalRequest, fc["approval_id"])
        assert a.status == "pending"
        _tact(client, workspace, alpha, pid, parent, "start")
        assert _tact(client, workspace, alpha, pid, parent, "complete").status_code == 409
        assert client.post(f"/v1/oadev/decompositions/{d['id']}/final-check", json={"network": workspace["id"],
                           "result": "approved"}, headers=bit).status_code == 409        # people decide in Approvals
        assert client.post(f"/v1/approvals/{a.id}/approve", json={"network": workspace["id"]}, headers=bit).status_code == 403
        assert client.post(f"/v1/projects/{pid}/tasks/{parent}/close", json={"network": workspace["id"], "reason": "r"},
                           headers=bit).status_code == 403                               # bit cannot bypass by closing
        assert client.post(f"/v1/approvals/{a.id}/approve", json={"network": workspace["id"]}, headers=adam).status_code == 200
        assert _plan(client, workspace, pid, parent)["current"]["final_check"]["status"] == "approved"
        assert _tact(client, workspace, alpha, pid, parent, "complete").status_code == 200
        assert "task.final_check.approved" in _actions(db)

    def test_an_explicit_waiver_by_a_person(self, client, workspace, db, people):
        pid, parent, alpha_mid, _ = self._person_parent(client, workspace, db)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        d = _decompose(client, workspace, adam, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid}],
                       final_check="none").json()["data"]["decomposition"]
        assert d["final_check"]["level"] == "none"
        tid = d["items"][0]["task"]["id"]
        _finish(client, workspace, alpha, pid, tid)
        _plan(client, workspace, pid, parent)
        _verify(client, workspace, adam, pid, tid, "accepted")
        assert _plan(client, workspace, pid, parent)["current"]["final_check"]["status"] == "not_required"
        _tact(client, workspace, alpha, pid, parent, "start")
        assert _tact(client, workspace, alpha, pid, parent, "complete").status_code == 200

    def test_a_rejected_final_check_keeps_the_parent_open(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
        alpha, beta, bit = _agent(workspace), _agent(workspace, "agent-beta"), _agent(workspace, "bit")
        d = _decompose(client, workspace, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}]
                       ).json()["data"]["decomposition"]
        client.post(f"/v1/oadev/decompositions/{d['id']}/confirm", json={"network": workspace["id"]}, headers=bit)
        tid = _item(_plan(client, workspace, pid, parent), "a")["task"]["id"]
        _finish(client, workspace, beta, pid, tid)
        _plan(client, workspace, pid, parent)
        _verify(client, workspace, alpha, pid, tid, "accepted")
        r = client.post(f"/v1/oadev/decompositions/{d['id']}/final-check",
                        json={"network": workspace["id"], "result": "rejected", "note": "要求を満たしていない"}, headers=bit)
        assert r.status_code == 200
        _tact(client, workspace, alpha, pid, parent, "start")
        r = _tact(client, workspace, alpha, pid, parent, "complete")
        assert r.status_code == 409 and "returned" in r.json()["message"]


class TestParentLevelLists:
    """§10 (Kie): the parent is primary; sub-tasks are not listed as its peers."""

    def test_default_list_is_parent_level_with_a_summary(self, client, workspace, db, people):
        pid, parent, alpha_mid, beta_mid, _ = _parent(client, workspace, db)
        alpha, beta, bit = _agent(workspace), _agent(workspace, "agent-beta"), _agent(workspace, "bit")
        d = _decompose(client, workspace, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid},
                                                               {"key": "b", "title": "B", "member_id": alpha_mid}]
                       ).json()["data"]["decomposition"]
        client.post(f"/v1/oadev/decompositions/{d['id']}/confirm", json={"network": workspace["id"]}, headers=bit)
        rows = client.get(f"/v1/projects/{pid}/tasks?network={workspace['id']}", headers=_tok(workspace)).json()["data"]
        assert [t["title"] for t in rows["tasks"]] == ["認証まわりを直す"] and rows["total"] == 1
        s = rows["tasks"][0]["sub_tasks"]
        assert s["items"] == 2 and s["settled"] == 0 and sorted(s["open"]) == ["a", "b"]
        # even filtered by assignee, a sub-task is not a peer of the parent in the project list
        mine = client.get(f"/v1/projects/{pid}/tasks?network={workspace['id']}&assignee=me", headers=beta).json()["data"]
        assert mine["tasks"] == []
        # "my tasks": the caller's sub-tasks come grouped under their parent, not flat
        me = client.get(f"/v1/oadev/tasks?network={workspace['id']}&assignee=me", headers=beta).json()["data"]
        assert me["tasks"] == []
        assert [(g["parent"]["title"], [t["title"] for t in g["sub_tasks"]]) for g in me["my_sub_tasks"]] == \
            [("認証まわりを直す", ["A"])]
        # and from the parent they are all there
        assert {i["key"] for i in _plan(client, workspace, pid, parent)["current"]["items"]} == {"a", "b"}
