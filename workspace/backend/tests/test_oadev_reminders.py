# -*- coding: utf-8 -*-
"""OAdev fork — prototype 3: delivery that actually reaches the assignee,
stall reminders / escalation, and the owner-action allow-list (Q3)."""

from datetime import datetime, timedelta, timezone

from app.models import Channel, ChannelMember, NotificationRecord
from app.oadev.infonotes import KINDS as N2_KINDS   # N2 notices (added to a project, …) are not reminders
from app.oadev.models import ProjectAssignment

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _act, _add_member, _agent, _create, _list, _one, _project


BRIEF = "proj-brief"


def _fresh_channel(client, ws, name=BRIEF):
    """A public channel created by a person with no agent participants."""
    r = client.post("/v1/events", json={
        "type": "network.channel.create", "source": "human:adam", "target": "core", "network": ws["id"],
        "payload": {"name": name, "title": name, "visibility": "public", "sender_email": "adam@acme.test",
                    "participants": []},
    }, headers=_tok(ws))
    assert r.status_code == 200, r.text
    return name


def _setup(client, ws, brief=True):
    """Project owned by adam (admin), members agent-alpha + mia, brief = a fresh channel without agents."""
    pid = _project(client, ws, _bearer("adam", ws))["id"]
    agent_mid = _add_member(client, ws, pid, "agent", "agent-alpha")
    mia_mid = _add_member(client, ws, pid, "human", "mia@acme.test")
    if brief:
        ch = _fresh_channel(client, ws)
        client.post(f"/v1/projects/{pid}/channels", json={"network": ws["id"], "channel": ch}, headers=_tok(ws))
        r = client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], "brief_channel": ch}, headers=_tok(ws))
        assert r.status_code == 200, r.text
    return pid, agent_mid, mia_mid


def _run(client, ws, headers=None):
    r = client.post("/v1/oadev/reminders/run", json={"network": ws["id"]}, headers=headers or _tok(ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]["actions"]


def _age(db, aid, hours, field="last_transition_at"):
    row = db.get(ProjectAssignment, aid)
    setattr(row, field, datetime.now(timezone.utc) - timedelta(hours=hours))
    db.commit()


def _events_for(client, ws, agent):
    """Exactly what an agent's connector polls: its channels, routed to it."""
    r = client.get(f"/v1/events?network={ws['id']}&member={agent}&target_agents={agent}&limit=200",
                   headers={**_tok(ws), "X-Agent-Name": agent})
    assert r.status_code == 200, r.text
    return [e for e in r.json()["data"]["events"] if (e.get("metadata") or {}).get("oadev")]


class TestDelivery:
    def test_agent_notice_reaches_the_assignee_only(self, client, workspace, people, db):
        _join(client, workspace, "agent-beta")
        pid, agent_mid, _ = _setup(client, workspace)
        ch = db.query(Channel).filter_by(workspace_id=workspace["id"], name=BRIEF).one()
        assert db.query(ChannelMember).filter_by(channel_id=ch.id, agent_name="agent-alpha").first() is None
        # N3: delivery makes the assignee a member of the project's 作業連絡 channel (not the brief)
        _create(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid)
        from app.oadev.models import Project as _P
        db.expire_all()
        work = db.get(_P, pid).work_channel_id
        assert work and db.query(ChannelMember).filter_by(channel_id=work, agent_name="agent-alpha").first() is not None
        assert db.query(ChannelMember).filter_by(channel_id=ch.id, agent_name="agent-alpha").first() is None
        got = _events_for(client, workspace, "agent-alpha")
        assert len(got) == 1
        e = got[0]
        assert e["source"] == "system:projects"
        assert e["metadata"]["target_agents"] == ["agent-alpha"] and e["metadata"]["oadev"]["kind"] == "assignment"
        assert e["payload"]["content"].startswith("@agent-alpha") and "X-Agent-Name: agent-alpha" in e["payload"]["content"]
        # another agent of the same channel is not woken by it
        db.add(ChannelMember(channel_id=ch.id, agent_name="agent-beta"))
        db.commit()
        assert _events_for(client, workspace, "agent-beta") == []

    def test_person_gets_an_inbox_notification(self, client, workspace, people, db):
        pid, _, mia_mid = _setup(client, workspace, brief=False)  # no brief channel: inbox still works
        _create(client, workspace, _bearer("adam", workspace), pid, "hearing", mia_mid)
        rows = db.query(NotificationRecord).filter_by(workspace_id=workspace["id"], recipient_email="mia@acme.test").filter(NotificationRecord.kind.notin_(N2_KINDS)).all()
        assert len(rows) == 1 and rows[0].kind == "oadev_assignment"


class TestReminders:
    def test_remind_every_interval_then_escalate_once(self, client, workspace, people, db):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid), "design")["id"]
        assert _run(client, workspace) == []  # fresh: not stalled
        _age(db, aid, 25)
        assert _one(_list(client, workspace, _tok(workspace), pid), "design")["stalled"] is True
        for n in (1, 2, 3):
            acts = _run(client, workspace)
            assert [(a["step"], a.get("count")) for a in acts] == [("remind", n)]
            assert _run(client, workspace) == []  # within the interval: nothing
            _age(db, aid, 25, "last_reminded_at")
        acts = _run(client, workspace)
        assert [a["step"] for a in acts] == ["escalate"]
        assert _run(client, workspace) == []  # escalated: stopped
        kinds = [e["metadata"]["oadev"]["kind"] for e in _events_for(client, workspace, "agent-alpha")]
        assert kinds == ["assignment", "reminder", "reminder", "reminder"]
        # the escalation went to the owner (adam, a person) through the inbox
        esc = db.query(NotificationRecord).filter_by(workspace_id=workspace["id"], recipient_email="adam@acme.test").filter(NotificationRecord.kind.notin_(N2_KINDS)).all()
        assert len(esc) == 1
        row = _one(_list(client, workspace, _tok(workspace), pid), "design")
        assert row["remind_count"] == 3 and row["escalated_at"]

    def test_transition_resets_and_stops(self, client, workspace, people, db):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid), "design")["id"]
        _age(db, aid, 25)
        assert [a["step"] for a in _run(client, workspace)] == ["remind"]
        r = _act(client, workspace, _agent(workspace), pid, aid, "accept")
        row = _one(r, "design")
        assert row["remind_count"] == 0 and row["last_reminded_at"] is None and row["stalled"] is False
        assert _run(client, workspace) == []
        # accepted-but-not-started is watched too (24h)
        _age(db, aid, 25)
        assert [a["step"] for a in _run(client, workspace)] == ["remind"]
        # in_progress waits 72h
        _act(client, workspace, _agent(workspace), pid, aid, "start")
        _age(db, aid, 48)
        assert _run(client, workspace) == []
        _age(db, aid, 73)
        assert [a["step"] for a in _run(client, workspace)] == ["remind"]
        # done is never reminded
        _act(client, workspace, _agent(workspace), pid, aid, "complete")
        _age(db, aid, 500)
        assert _run(client, workspace) == []

    def test_double_run_sends_once(self, client, workspace, people, db):
        from app.oadev.reminders import run_for_workspace
        from app.models import Workspace
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid), "design")["id"]
        _age(db, aid, 25)
        ws = db.get(Workspace, workspace["id"])
        # two runners that both read the row before either wrote: the claim lets one through
        stale = db.get(ProjectAssignment, aid)
        db.expunge(stale)
        first = run_for_workspace(db, ws)
        from app.oadev.reminders import _claim
        assert _claim(db, stale, {"remind_count": 1}) is False
        assert len(first) == 1 and _run(client, workspace) == []
        assert len([e for e in _events_for(client, workspace, "agent-alpha")
                    if e["metadata"]["oadev"]["kind"] == "reminder"]) == 1

    def test_person_assignee_is_reminded_by_inbox(self, client, workspace, people, db):
        pid, _, mia_mid = _setup(client, workspace)
        aid = _one(_create(client, workspace, _bearer("adam", workspace), pid, "hearing", mia_mid), "hearing")["id"]
        _age(db, aid, 25)
        assert [a["step"] for a in _run(client, workspace)] == ["remind"]
        rows = db.query(NotificationRecord).filter_by(workspace_id=workspace["id"], recipient_email="mia@acme.test").filter(NotificationRecord.kind.notin_(N2_KINDS)).all()
        assert len(rows) == 2  # request notice + reminder

    def test_runner_auth(self, client, workspace, people):
        r = client.post("/v1/oadev/reminders/run", json={"network": workspace["id"]}, headers=_bearer("vic", workspace))
        assert r.status_code == 403
        assert _run(client, workspace, _bearer("adam", workspace)) == []


class TestOwnerActionsAllowList:
    def _done(self, client, ws, pid, aid):
        for action in ("accept", "start", "complete"):
            assert _act(client, ws, _agent(ws), pid, aid, action).status_code == 200

    def test_machine_and_other_agents_refused_people_and_bit_allowed(self, client, workspace, people):
        _join(client, workspace, "bit")
        _join(client, workspace, "agent-beta")
        pid, agent_mid, mia_mid = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]  # create: edit
        self._done(client, workspace, pid, aid)
        refused = [_tok(workspace), _agent(workspace, "agent-beta"), _agent(workspace, "agent-alpha"),
                   _bearer("mia", workspace)]  # mia: project member, not owner
        for h in refused:
            r = _act(client, workspace, h, pid, aid, "reopen")
            assert r.status_code == 403, h
        # the token-only caller cannot reassign or delete either, and sees no owner buttons
        r = client.patch(f"/v1/projects/{pid}/assignments/{aid}", json={"network": workspace["id"], "member_id": mia_mid},
                         headers=_tok(workspace))
        assert r.status_code == 403
        assert client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={workspace['id']}",
                             headers=_tok(workspace)).status_code == 403
        acts = _one(_list(client, workspace, _tok(workspace), pid), "design")["actions"]
        assert "reopen" not in acts and "delete" not in acts and "edit_note" in acts
        # bit (agent principal) may act for people
        assert _act(client, workspace, _agent(workspace, "bit"), pid, aid, "reopen").status_code == 200
        # a signed-in admin may too
        r = client.patch(f"/v1/projects/{pid}/assignments/{aid}", json={"network": workspace["id"], "member_id": mia_mid},
                         headers=_bearer("adam", workspace))
        assert r.status_code == 200
        assert client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={workspace['id']}",
                             headers=_bearer("adam", workspace)).status_code == 200

    def test_project_owner_person_allowed(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        _add_member(client, workspace, pid, "human", "mia@acme.test", role="owner")
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        _act(client, workspace, _agent(workspace), pid, aid, "decline")
        assert _act(client, workspace, _bearer("mia", workspace), pid, aid, "rerequest").status_code == 200

    def test_proxy_agents_come_from_config(self, client, workspace, people, monkeypatch):
        monkeypatch.setenv("OADEV_PROXY_AGENTS", "agent-alpha")
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        _act(client, workspace, _agent(workspace), pid, aid, "decline")
        assert _act(client, workspace, _agent(workspace), pid, aid, "rerequest").status_code == 200
