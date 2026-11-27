# -*- coding: utf-8 -*-
"""OAdev fork — U8: nobody checks their own work, on every path.

Prototype 9 §10 (Kie): a parent's assignee never does its final check and a
sub-task's assignee never verifies it. The agent routes already held; a
person-level final check is an upstream approval, and an owner can close a
parent — both had let the assignee through."""

from app.models import ApprovalRequest

from tests.test_visibility import _bearer, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _finish, _plan, _verify
from tests.test_oadev_inbox import _data
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task, _tact


def _member_id(client, ws, pid, ref):
    r = client.get(f"/v1/projects/{pid}?network={ws['id']}", headers=_tok(ws))
    assert r.status_code == 200, r.text
    return next(m["id"] for m in r.json()["data"]["members"] if m["ref"] == ref)


def _detail(client, ws, who, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}?network={ws['id']}", headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return {a["name"] for a in d["actions"]}, {(b["name"], b["reason_code"]) for b in d["blocked"]}


def _waiting_final_check(client, ws, db):
    """mia asks adam (admin, the project's owner) for a parent; adam splits it into
    a (agent-alpha) and b (mia); both are verified, so a person's final check waits."""
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam_mid = _member_id(client, ws, pid, "adam@acme.test")
    adam, mia, alpha = _bearer("adam", ws), _bearer("mia", ws), _agent(ws)
    parent = _task(client, ws, mia, pid, adam_mid, title="人の親").json()["data"]["task"]["id"]
    assert _tact(client, ws, adam, pid, parent, "accept").status_code == 200
    r = _decompose(client, ws, adam, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid},
                                                   {"key": "b", "title": "B", "member_id": mia_mid}],
                   final_check="person")
    assert r.status_code == 200, r.text
    d = r.json()["data"]["decomposition"]
    plan = _plan(client, ws, pid, parent)
    ta = next(i for i in plan["current"]["items"] if i["key"] == "a")["task"]["id"]
    tb = next(i for i in plan["current"]["items"] if i["key"] == "b")["task"]["id"]
    _finish(client, ws, alpha, pid, ta)
    _finish(client, ws, mia, pid, tb)
    _plan(client, ws, pid, parent)
    return pid, parent, d["id"], ta, tb


class TestSelfFinalCheck:
    def test_the_assignee_cannot_approve_close_or_see_it_in_the_inbox(self, client, workspace, db, people):
        ws = workspace
        pid, parent, did, ta, tb = _waiting_final_check(client, ws, db)
        adam, mia = _bearer("adam", ws), _bearer("mia", ws)

        # verification: the sub-task's own assignee is refused on the person path too
        assert _verify(client, ws, mia, pid, tb, "accepted").status_code == 403
        assert _verify(client, ws, adam, pid, ta, "accepted").status_code == 200
        assert _verify(client, ws, adam, pid, tb, "accepted").status_code == 200

        fc = _plan(client, ws, pid, parent)["current"]["final_check"]
        assert fc["level"] == "person" and fc["status"] == "pending"
        aid = fc["approval_id"]

        # the screen: adam (the parent's assignee) is told why, and has no inbox row
        names, blocked = _detail(client, ws, "adam", pid, parent)
        assert "approve_final" not in names and ("approve_final", "self_final_check") in blocked
        assert "close" not in names and ("close", "self_final_check") in blocked
        assert f"final_check:{did}" not in [i["id"] for i in _data(client, ws, "adam")["items"]]
        names, _ = _detail(client, ws, "mia", pid, parent)
        assert "approve_final" in names
        assert f"final_check:{did}" in [i["id"] for i in _data(client, ws, "mia")["items"]]

        # the API: the approvals route and the owner's close refuse adam
        r = client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=adam)
        assert r.status_code == 403 and "own assignee" in r.json()["message"]
        r = client.post(f"/v1/approvals/{aid}/reject", json={"network": ws["id"], "note": "x"}, headers=adam)
        assert r.status_code == 403
        r = client.post(f"/v1/projects/{pid}/tasks/{parent}/close", json={"network": ws["id"], "reason": "急ぐ"}, headers=adam)
        assert r.status_code == 403 and "own assignee" in r.json()["message"]
        db.expire_all()
        assert db.get(ApprovalRequest, aid).status == "pending"

        # someone else decides it, and the parent completes
        assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=mia).status_code == 200
        assert _plan(client, ws, pid, parent)["current"]["final_check"]["status"] == "approved"
        _tact(client, ws, adam, pid, parent, "start")
        assert _tact(client, ws, adam, pid, parent, "complete").status_code == 200

    def test_other_approvals_are_left_alone(self, client, workspace, db, people):
        """The hook judges only final-check approvals; an ordinary approval resolves as before."""
        ws = workspace
        a = ApprovalRequest(workspace_id=ws["id"], channel_name="general", requested_by="agent-alpha", kind="permission",
                            action="x", details="y", required_role="any", status="pending")
        db.add(a)
        db.commit()
        assert client.post(f"/v1/approvals/{a.id}/approve", json={"network": ws["id"]}, headers=_bearer("adam", ws)).status_code == 200
