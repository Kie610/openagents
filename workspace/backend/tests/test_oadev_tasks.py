# -*- coding: utf-8 -*-
"""OAdev fork — prototype 4: tasks on the shared state machine, creation
rights (D4), self-assignment, member removal, task channels, batched
reminders / escalations, list filters and the cross-workspace list."""

from datetime import datetime, timedelta, timezone

from app.models import NotificationRecord
from app.oadev.models import ProjectAssignment, ProjectTask

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _act as _act_assignment, _add_member, _agent, _create as _create_assignment, _project
from tests.test_oadev_reminders import BRIEF, _events_for, _fresh_channel, _run, _setup


def _task(client, ws, headers, pid, member_id, title="Write tests", **extra):
    return client.post(f"/v1/projects/{pid}/tasks",
                       json={"network": ws["id"], "title": title, "member_id": member_id, **extra}, headers=headers)


def _tact(client, ws, headers, pid, tid, action, reason=None):
    return client.post(f"/v1/projects/{pid}/tasks/{tid}/{action}", json={"network": ws["id"], "reason": reason},
                       headers=headers)


def _list(client, ws, headers, pid, query=""):
    r = client.get(f"/v1/projects/{pid}/tasks?network={ws['id']}{query}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _age(db, model, item_id, hours, field="last_transition_at"):
    row = db.get(model, item_id)
    setattr(row, field, datetime.now(timezone.utc) - timedelta(hours=hours))
    db.commit()


def _kinds(client, ws, agent):
    return [e["metadata"]["oadev"]["kind"] for e in _events_for(client, ws, agent)]


class TestCreate:
    def test_person_creates_for_agent_with_notice(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        r = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid, phase="test", note="pytest")
        assert r.status_code == 200, r.text
        t = r.json()["data"]["task"]
        assert t["status"] == "requested" and t["title"] == "Write tests" and t["phase"] == "test"
        assert t["assignee"]["ref"] == "agent-alpha" and t["created_by"] == "human:adam@acme.test"
        evs = _events_for(client, workspace, "agent-alpha")
        assert [e["metadata"]["oadev"]["kind"] for e in evs] == ["task"]
        content = evs[0]["payload"]["content"]
        assert "タスク「Write tests」" in content and f"/tasks/{t['id']}/accept" in content

    def test_self_assigned_starts_accepted_without_notice(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        r = _task(client, workspace, _agent(workspace), pid, agent_mid, title="My own chore")
        assert r.status_code == 200, r.text
        t = r.json()["data"]["task"]
        assert t["status"] == "accepted" and t["responded_by"] == "openagents:agent-alpha"
        assert _events_for(client, workspace, "agent-alpha") == []
        assert _tact(client, workspace, _agent(workspace), pid, t["id"], "start").status_code == 200

    def test_creation_rights_d4(self, client, workspace, people):
        _join(client, workspace, "agent-beta")
        _join(client, workspace, "bit")
        pid, agent_mid, mia_mid = _setup(client, workspace)
        _add_member(client, workspace, pid, "agent", "agent-beta")
        assert _task(client, workspace, _agent(workspace, "agent-beta"), pid, agent_mid).status_code == 403
        assert _task(client, workspace, _tok(workspace), pid, agent_mid).status_code == 403          # machine
        assert _task(client, workspace, _bearer("vic", workspace), pid, agent_mid).status_code == 403  # viewer
        assert _task(client, workspace, _agent(workspace, "bit"), pid, agent_mid).status_code == 200   # proxy
        assert _task(client, workspace, _bearer("mia", workspace), pid, agent_mid).status_code == 200  # member
        assert _task(client, workspace, _agent(workspace), pid, agent_mid).status_code == 200          # self

    def test_validation(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        h = _bearer("adam", workspace)
        assert _task(client, workspace, h, pid, agent_mid, title="  ").status_code == 400
        assert _task(client, workspace, h, pid, agent_mid, phase="deploy").status_code == 400
        assert _task(client, workspace, h, pid, "not-a-uuid").status_code == 400
        assert _task(client, workspace, h, pid, agent_mid, channel="no-such").status_code == 400


class TestStateMachine:
    def test_same_transitions_as_assignments(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        tid = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid).json()["data"]["task"]["id"]
        me = _agent(workspace)
        assert _tact(client, workspace, me, pid, tid, "start").status_code == 409
        assert _tact(client, workspace, _tok(workspace), pid, tid, "accept").status_code == 403  # no X-Agent-Name
        for action, status in (("accept", "accepted"), ("start", "in_progress"), ("complete", "done")):
            r = _tact(client, workspace, me, pid, tid, action)
            assert r.status_code == 200 and r.json()["data"]["task"]["status"] == status
        assert _tact(client, workspace, me, pid, tid, "reopen").status_code == 403  # owner action
        assert _tact(client, workspace, _bearer("adam", workspace), pid, tid, "reopen").status_code == 200

    def test_edit_and_reassign_rights(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        tid = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid).json()["data"]["task"]["id"]
        url = f"/v1/projects/{pid}/tasks/{tid}"
        # the assignee may edit its own task's text; a stranger may not
        r = client.patch(url, json={"network": workspace["id"], "title": "Renamed"}, headers=_agent(workspace))
        assert r.status_code == 200 and r.json()["data"]["task"]["title"] == "Renamed"
        assert client.patch(url, json={"network": workspace["id"], "title": "x"},
                            headers=_bearer("mia", workspace)).status_code == 403
        # reassign: manage only
        assert client.patch(url, json={"network": workspace["id"], "member_id": mia_mid},
                            headers=_agent(workspace)).status_code == 403
        r = client.patch(url, json={"network": workspace["id"], "member_id": mia_mid}, headers=_bearer("adam", workspace))
        t = r.json()["data"]["task"]
        assert t["status"] == "requested" and t["assignee"]["ref"] == "mia@acme.test"
        assert client.delete(f"{url}?network={workspace['id']}", headers=_agent(workspace)).status_code == 403
        assert client.delete(f"{url}?network={workspace['id']}", headers=_bearer("adam", workspace)).status_code == 200


class TestMemberRemoval:
    def test_unfinished_blocks_finished_survives(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        tid = _task(client, workspace, _agent(workspace), pid, agent_mid).json()["data"]["task"]["id"]  # accepted
        url = f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}"
        assert client.delete(url, headers=_tok(workspace)).status_code == 409
        for action in ("start", "complete"):
            _tact(client, workspace, _agent(workspace), pid, tid, action)
        assert client.delete(url, headers=_tok(workspace)).status_code == 200
        t = _list(client, workspace, _tok(workspace), pid)["tasks"][0]
        assert t["status"] == "done" and t["assignee"]["member_id"] is None
        assert t["assignee"]["ref"] == "agent-alpha" and t["stalled"] is False


class TestChannels:
    def test_task_channel_wins_over_brief(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        other = _fresh_channel(client, workspace, "task-room")
        r = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid, channel=other)
        assert r.json()["data"]["task"]["channel"] == other
        evs = _events_for(client, workspace, "agent-alpha")
        assert [e["target"] for e in evs] == [f"channel/{other}"]


class TestBatchedReminders:
    def test_one_message_per_assignee_across_kinds(self, client, workspace, people, db):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _create_assignment(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid)
        aid = next(a["id"] for a in aid.json()["data"]["assignments"])
        t1 = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid, title="T1").json()["data"]["task"]["id"]
        t2 = _task(client, workspace, _bearer("adam", workspace), pid, agent_mid, title="T2").json()["data"]["task"]["id"]
        _age(db, ProjectAssignment, aid, 25)
        _age(db, ProjectTask, t1, 25)
        _age(db, ProjectTask, t2, 25)
        before = len(_events_for(client, workspace, "agent-alpha"))
        acts = _run(client, workspace)
        assert sorted(a["kind"] for a in acts) == ["assignment", "task", "task"] and {a["step"] for a in acts} == {"remind"}
        evs = _events_for(client, workspace, "agent-alpha")[before:]
        assert len(evs) == 1  # woken once
        meta = evs[0]["metadata"]["oadev"]
        assert meta["kind"] == "reminder" and len(meta["items"]) == 3
        content = evs[0]["payload"]["content"]
        assert "3 件" in content and "タスク「T1」" in content and "タスク「T2」" in content
        assert _run(client, workspace) == []  # no double send

    def test_escalation_one_per_project_and_unassigned_skipped(self, client, workspace, people, db):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        ids = [_task(client, workspace, _bearer("adam", workspace), pid, mia_mid, title=f"H{i}").json()["data"]["task"]["id"]
               for i in range(2)]
        for tid in ids:
            row = db.get(ProjectTask, tid)
            row.remind_count = 3
            row.last_transition_at = datetime.now(timezone.utc) - timedelta(hours=100)
            row.last_reminded_at = datetime.now(timezone.utc) - timedelta(hours=25)
        db.commit()
        before = db.query(NotificationRecord).filter_by(recipient_email="adam@acme.test").count()
        acts = _run(client, workspace)
        assert [a["step"] for a in acts] == ["escalate", "escalate"]
        assert db.query(NotificationRecord).filter_by(recipient_email="adam@acme.test").count() == before + 1
        # an unassigned (member removed) task is never reminded
        done = _task(client, workspace, _agent(workspace), pid, agent_mid, title="mine").json()["data"]["task"]["id"]
        for a in ("start", "complete"):
            _tact(client, workspace, _agent(workspace), pid, done, a)
        client.delete(f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}", headers=_tok(workspace))
        _tact(client, workspace, _bearer("adam", workspace), pid, done, "reopen")  # in_progress, no assignee
        _age(db, ProjectTask, done, 200)
        assert _run(client, workspace) == []

    def test_assignment_reminders_still_reset_and_stop(self, client, workspace, people, db):
        """Prototype 3 acceptance on the assignment side, after batching."""
        pid, agent_mid, _ = _setup(client, workspace)
        r = _create_assignment(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid)
        aid = r.json()["data"]["assignments"][0]["id"]
        _age(db, ProjectAssignment, aid, 25)
        assert [a["step"] for a in _run(client, workspace)] == ["remind"]
        _act_assignment(client, workspace, _agent(workspace), pid, aid, "accept")
        assert _run(client, workspace) == []
        _age(db, ProjectAssignment, aid, 25)
        for _ in range(3):
            assert [a["step"] for a in _run(client, workspace)] == ["remind"]
            _age(db, ProjectAssignment, aid, 25, "last_reminded_at")
        assert [a["step"] for a in _run(client, workspace)] == ["escalate"]
        assert _run(client, workspace) == []


class TestLists:
    def test_filters_sort_and_paging(self, client, workspace, people, db):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        h = _bearer("adam", workspace)
        a = _task(client, workspace, h, pid, agent_mid, title="A", phase="design").json()["data"]["task"]["id"]
        b = _task(client, workspace, h, pid, mia_mid, title="B", phase="test").json()["data"]["task"]["id"]
        c = _task(client, workspace, _agent(workspace), pid, agent_mid, title="C").json()["data"]["task"]["id"]
        _age(db, ProjectTask, b, 30)
        assert [t["title"] for t in _list(client, workspace, h, pid)["tasks"]] == ["A", "B", "C"]
        assert [t["title"] for t in _list(client, workspace, h, pid, "&sort=stalled")["tasks"]][0] == "B"
        assert [t["title"] for t in _list(client, workspace, h, pid, "&status=accepted")["tasks"]] == ["C"]
        assert {t["title"] for t in _list(client, workspace, h, pid, "&status=requested,accepted")["tasks"]} == {"A", "B", "C"}
        assert [t["title"] for t in _list(client, workspace, h, pid, "&phase=test")["tasks"]] == ["B"]
        assert [t["title"] for t in _list(client, workspace, h, pid, "&stalled=true")["tasks"]] == ["B"]
        mine = _list(client, workspace, _agent(workspace), pid, "&assignee=me")
        assert [t["title"] for t in mine["tasks"]] == ["A", "C"]
        page = _list(client, workspace, h, pid, "&limit=2&offset=1")
        assert page["total"] == 3 and [t["title"] for t in page["tasks"]] == ["B", "C"]
        assert client.get(f"/v1/projects/{pid}/tasks?network={workspace['id']}&status=bogus",
                          headers=h).status_code == 400

    def test_cross_workspace_my_tasks(self, client, workspace, people):
        p1, m1, _ = _setup(client, workspace)
        p2 = _project(client, workspace, _bearer("adam", workspace), "Second")["id"]
        m2 = _add_member(client, workspace, p2, "agent", "agent-alpha")
        _task(client, workspace, _agent(workspace), p1, m1, title="one")
        _task(client, workspace, _agent(workspace), p2, m2, title="two")
        r = client.get(f"/v1/oadev/tasks?network={workspace['id']}&assignee=me", headers=_agent(workspace))
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["total"] == 2 and {t["project_name"] for t in data["tasks"]} == {"OpenAgents dev", "Second"}
        assert client.get(f"/v1/oadev/tasks?network={workspace['id']}&assignee=me",
                          headers=_tok(workspace)).status_code == 400  # machine is nobody
