# -*- coding: utf-8 -*-
"""OAdev fork — a workflow gate in a project you are not a member of reaches your inbox (Q3 follow-up, 2026-12-01).

Kie reported (trial, 2026-11-30) that a gate in 「E2E 実地」, a project Kie is not a member of, was only visible in
#通知. The server could not reproduce it; this pins the rule: whoever may decide the gate — the workspace owner and
an admin alike — gets it under 要対応, with approve / reject, project membership or not. The step's own assignee
(an agent here) is never offered it."""
from app.models import User, WorkspaceMembership

from tests.test_visibility import _bearer, _claims, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_inbox import _data
from tests.test_oadev_tasks import _tact
from tests.test_oadev_workflows import _get, _start, _task_of, _wf


def _owner(db, ws, people, name="olga"):
    """A workspace owner beside the people fixture (adam admin, mia member, vic viewer)."""
    email = f"{name}@acme.test"
    user = User(email=email, display_name=name.capitalize())
    db.add(user)
    db.flush()
    db.add(WorkspaceMembership(workspace_id=ws["id"], user_id=user.id, role="owner"))
    db.commit()
    people[name] = _claims(email, name.capitalize())
    return name


def test_a_gate_in_a_project_you_are_not_in_reaches_your_inbox(client, workspace, db, people):
    ws = workspace
    olga = _owner(db, ws, people)
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "E2E 実地のような", "create_channels": True},
                    headers=_tok(ws))                                    # no person is a member; #全体 and #通知 exist
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["id"]
    agent_mid = _add_member(client, ws, pid, "agent", "agent-alpha")
    r = client.post(f"/v1/projects/{pid}/assignments", json={"network": ws["id"], "phase": "research", "member_id": agent_mid},
                    headers=_tok(ws))
    assert r.status_code == 200, r.text
    members = client.get(f"/v1/projects/{pid}", params={"network": ws["id"]}, headers=_tok(ws)).json()["data"]["members"]
    assert {m["ref"] for m in members if m["kind"] == "human"} == set(), members

    adam = _bearer("adam", ws)   # an admin may define and start it without joining the project
    wf = _wf(client, ws, adam, pid, steps=[{"key": "review", "phase": "research", "title": "レビュー",
                                                "requires_approval": True}]).json()["data"]["workflow"]
    rid = _start(client, ws, adam, wf["id"]).json()["data"]["run"]["id"]
    tid = _task_of(_get(client, ws, rid), "review")
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _agent(ws), pid, tid, a).status_code == 200, a

    members = client.get(f"/v1/projects/{pid}", params={"network": ws["id"]}, headers=_tok(ws)).json()["data"]["members"]
    assert {m["ref"] for m in members if m["kind"] == "human"} == set(), members

    # nobody opened the run: reading the inbox is enough to open the gate and list it
    for who in (olga, "adam"):
        data = _data(client, ws, who)
        items, sig = data["items"], data["counts"]["signals"]
        rows = [i for i in items if i["kind"] == "approval" and i["ref"].get("project_id") == pid]
        assert len(rows) == 1, (who, [(i["kind"], i["summary"]["what"]) for i in items])
        row = rows[0]
        assert row["section"] == "action", (who, row["section"])
        assert {"approve", "reject"} <= {a["name"] for a in row["actions"]} or \
            {"approve_gate", "reject_gate"} <= {a["name"] for a in row["actions"]}, (who, row["actions"])
        # Kie 2026-12-01: the badge counted it but the row was not found under 「タスク」. The row carries the step's
        # task, so every place that counts it leads to it: the rail, the project's 「タスク」, the task itself
        assert row["ref"].get("task_id") == tid, (who, row["ref"])
        assert sig["projects"][pid]["red"] == 1, (who, sig["projects"].get(pid))
        assert sig["project_tasks"][pid]["red"] == 1, (who, sig["project_tasks"].get(pid))
        assert sig["tasks"][tid]["red"] == 1, (who, sig["tasks"].get(tid))
        # and in general: every red count is backed by that many rows
        red_rows = [i for i in items if i.get("level") == "action" and not i.get("read")]
        assert sig["home"]["red"] == len(red_rows), (who, sig["home"], len(red_rows))
        for p, cell in sig["projects"].items():
            assert cell["red"] == sum(1 for i in red_rows if i["ref"].get("project_id") == p), (who, p)
        for p, cell in sig["project_tasks"].items():
            assert cell["red"] == sum(1 for i in red_rows if i["ref"].get("project_id") == p and i["ref"].get("task_id")), (who, p)
    aid = _get(client, ws, rid)["steps"][0]["state"]["approval"]["id"]
    assert row["ref"]["approval_id"] == aid

    # the owner, not a member, decides it from there
    r = client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=_bearer(olga, ws))
    assert r.status_code == 200, r.text
    assert not [i for i in _data(client, ws, "adam")["items"] if i["ref"].get("approval_id") == aid]
