# -*- coding: utf-8 -*-
"""OAdev fork — prototype 8: the delivery role (transform mod) and the
connector turn gate's backend side (holds, release, fail-open report)."""

from sqlalchemy import select

from app.models import Channel, ChannelMember
from app.oadev.models import AuditLog, OadevTurnHold

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_reminders import BRIEF, _events_for, _fresh_channel, _setup
from tests.test_oadev_tasks import _task
from tests.test_oadev_workflows import _finish_task, _get, _ready, _start, _task_of


def _say(client, ws, content, *, by="adam", channel=BRIEF, agent=None, metadata=None, reply_to=None):
    body = {"type": "workspace.message.posted", "target": f"channel/{channel}", "network": ws["id"],
            "payload": {"content": content, "message_type": "chat"}}
    if agent:
        body["source"] = f"openagents:{agent}"
        headers = _agent(ws, agent)
    else:
        body["source"] = f"human:{by}"
        body["payload"]["sender_email"] = f"{by}@acme.test"
        headers = _tok(ws)
    if metadata:
        body["metadata"] = metadata
    if reply_to:
        body["payload"]["reply_to"] = reply_to  # the web composer's quote; upstream turns it into metadata.reply_to
    r = client.post("/v1/events", json=body, headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return d.get("id"), d.get("metadata") or {}


def _channel(db, name=BRIEF):
    db.expire_all()
    return db.execute(select(Channel).where(Channel.name == name)).scalar_one()


def _passive(db, agents, name=BRIEF, mode="passive"):
    ch = _channel(db, name)
    ch.response_mode = mode
    have = {m.agent_name for m in db.execute(select(ChannelMember).where(ChannelMember.channel_id == ch.id)).scalars()}
    for a in agents:
        if a not in have:
            db.add(ChannelMember(channel_id=ch.id, agent_name=a))
    db.commit()
    return ch


def _targets(meta):
    return meta.get("target_agents")


class TestFillIn:
    def test_no_rule_means_nobody_and_reason_is_recorded(self, client, workspace, db, people):
        _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"])
        eid, meta = _say(client, workspace, "これどう思う？")
        assert _targets(meta) == ["__no_response__"]
        assert meta["oadev_routing"]["reason"] == "no_rule_matched"
        r = client.get(f"/v1/oadev/routing/{eid}?network={workspace['id']}", headers=_tok(workspace))
        assert r.status_code == 200 and r.json()["data"]["woke_nobody"] is True
        assert r.json()["data"]["routing"]["reason"] == "no_rule_matched"

    def test_task_rule_fills_one_and_splits_to_nobody(self, client, workspace, db, people):
        pid, alpha_mid, _ = _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        beta_mid = _add_member(client, workspace, pid, "agent", "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"])
        adam = _bearer("adam", workspace)
        assert _task(client, workspace, adam, pid, alpha_mid, title="A", channel=BRIEF).status_code == 200
        eid, meta = _say(client, workspace, "進み具合は？")
        assert _targets(meta) == ["agent-alpha"] and meta["oadev_routing"]["rule"] == "task"
        fill = db.execute(select(AuditLog).where(AuditLog.action == "routing.fill")).scalars().one()
        assert fill.target_id == eid and fill.diff["rule"] == [None, "task"]
        _task(client, workspace, adam, pid, beta_mid, title="B", channel=BRIEF)
        _, meta = _say(client, workspace, "どう？")
        assert _targets(meta) == ["__no_response__"]
        assert meta["oadev_routing"]["reason"] == "ambiguous"
        assert set(meta["oadev_routing"]["candidates"]) == {"agent-alpha", "agent-beta"}

    def test_reply_rule_beats_task_rule(self, client, workspace, db, people):
        pid, alpha_mid, _ = _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        beta_mid = _add_member(client, workspace, pid, "agent", "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"])
        adam = _bearer("adam", workspace)
        _task(client, workspace, adam, pid, alpha_mid, title="A", channel=BRIEF)
        _task(client, workspace, adam, pid, beta_mid, title="B", channel=BRIEF)
        beta_eid, _ = _say(client, workspace, "終わりました", agent="agent-beta")
        _, meta = _say(client, workspace, "ありがとう、ここだけ直して", reply_to=beta_eid)
        assert _targets(meta) == ["agent-beta"] and meta["oadev_routing"]["rule"] == "reply"

    def test_agent_posts_are_never_filled(self, client, workspace, db, people):
        pid, alpha_mid, _ = _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        beta_mid = _add_member(client, workspace, pid, "agent", "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"])
        _task(client, workspace, _bearer("adam", workspace), pid, beta_mid, title="B", channel=BRIEF)
        _, meta = _say(client, workspace, "共有です（メンション無し）", agent="agent-alpha")
        assert _targets(meta) == ["__no_response__"] and "oadev_routing" not in meta

    def test_people_only_and_explicit_mentions_are_left_alone(self, client, workspace, db, people):
        pid, alpha_mid, _ = _setup(client, workspace)
        _passive(db, ["agent-alpha"])
        _task(client, workspace, _bearer("adam", workspace), pid, alpha_mid, title="A", channel=BRIEF)
        _, meta = _say(client, workspace, "@all 明日は休みます")
        assert _targets(meta) == ["__no_response__"] and meta["oadev_routing"]["reason"] == "addressed_to_people"
        _, meta = _say(client, workspace, "@agent-alpha お願い")
        assert _targets(meta) == ["agent-alpha"] and "oadev_routing" not in meta  # upstream decided

    def test_unlinked_channels_are_untouched(self, client, workspace, db, people):
        _setup(client, workspace)
        other = _fresh_channel(client, workspace, "not-a-project")
        _passive(db, ["agent-alpha"], name=other)
        _, meta = _say(client, workspace, "独り言", channel=other)
        assert _targets(meta) == ["__no_response__"] and "oadev_routing" not in meta


class TestWorkflowRule:
    def test_running_step_wakes_its_agent_and_waiting_approval_wakes_nobody(self, client, workspace, db, people):
        steps = [{"key": "s", "phase": "test", "requires_approval": True}]
        pid, _, _, wf = _ready(client, workspace, steps=steps)
        _passive(db, ["agent-alpha", "bit"])
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
        tid = _task_of(_get(client, workspace, rid), "s")
        for a in ("accept", "start"):
            client.post(f"/v1/projects/{pid}/tasks/{tid}/{a}", json={"network": workspace["id"]}, headers=alpha)
        _, meta = _say(client, workspace, "状況は？")
        assert _targets(meta) == ["agent-alpha"] and meta["oadev_routing"]["rule"] == "workflow"
        client.post(f"/v1/projects/{pid}/tasks/{tid}/complete", json={"network": workspace["id"]}, headers=alpha)
        assert _get(client, workspace, rid)["status"] == "waiting_approval"
        _, meta = _say(client, workspace, "状況は？")
        assert _targets(meta) == ["__no_response__"] and meta["oadev_routing"]["reason"] == "waiting_approval"


class TestAllAgents:
    def test_at_agents_wakes_every_agent_participant_people_only(self, client, workspace, db, people):
        _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"])
        _, meta = _say(client, workspace, "@agents 今日の予定を共有してください")
        assert set(_targets(meta)) == {"agent-alpha", "agent-beta"} and meta["oadev_routing"]["rule"] == "all_agents"
        _, meta = _say(client, workspace, "@agents ping", agent="agent-alpha")
        assert _targets(meta) == ["__no_response__"]          # agents cannot fan out
        _, meta = _say(client, workspace, "`@agents` という記法があります")
        assert _targets(meta) == ["__no_response__"]                # code spans are not mentions


class TestFallbackSuppression:
    def test_proactive_project_channel_without_router_wakes_nobody_unasked(self, client, workspace, db, people):
        _setup(client, workspace)
        _join(client, workspace, "agent-beta")
        _passive(db, ["agent-alpha", "agent-beta"], mode="proactive")
        _, meta = _say(client, workspace, "誰か見てくれる？")
        assert _targets(meta) == ["__no_response__"]
        _, meta = _say(client, workspace, "@agent-alpha 見てくれる？")
        assert _targets(meta) == ["agent-alpha"], meta               # an explicit mention is kept


class TestSenderRemoval:
    def test_an_agent_never_wakes_itself(self, client, workspace, db, people):
        ch = _fresh_channel(client, workspace, "solo")
        _passive(db, ["agent-alpha"], name=ch, mode="proactive")  # single agent, no router key → fallback = itself
        _, meta = _say(client, workspace, "メモ", channel=ch, agent="agent-alpha")
        assert "agent-alpha" not in (_targets(meta) or [])


class TestTurnHolds:
    def _waiting(self, client, workspace, db):
        steps = [{"key": "s", "phase": "test", "requires_approval": True}]
        pid, _, _, wf = _ready(client, workspace, steps=steps)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        rid = _start(client, workspace, adam, wf["id"]).json()["data"]["run"]["id"]
        _finish_task(client, workspace, pid, _task_of(_get(client, workspace, rid), "s"), alpha)
        run = _get(client, workspace, rid)
        aid = next(s for s in run["steps"] if s["key"] == "s")["state"]["approval"]["id"]
        return rid, aid

    def _gate(self, tc, workspace, agent="agent-alpha", **q):
        qs = "&".join(f"{k}={v}" for k, v in q.items())
        r = tc.get(f"/v1/oadev/turn-gate?network={workspace['id']}&channel={BRIEF}&agent={agent}&{qs}",
                       headers=_agent(workspace, agent))
        assert r.status_code == 200, r.text
        return r.json()["data"]

    def test_hold_is_recorded_once_and_released_on_approval(self, client, workspace, db, people):
        rid, aid = self._waiting(client, workspace, db)
        g = self._gate(client, workspace, event_id="ev-1", client="oadev-gate/1")
        assert g["allowed"] is False and g["enforced"] is True
        self._gate(client, workspace, event_id="ev-1", client="oadev-gate/1")   # re-check: still one hold
        assert self._gate(client, workspace)["enforced"] is False                # no hook → not enforced
        holds = db.execute(select(OadevTurnHold)).scalars().all()
        assert [(h.agent_name, h.event_id, h.run_id) for h in holds] == [("agent-alpha", "ev-1", rid)]
        before = len(_events_for(client, workspace, "agent-alpha"))
        r = client.post(f"/v1/approvals/{aid}/approve", json={"network": workspace["id"]}, headers=_bearer("adam", workspace))
        assert r.status_code == 200
        assert self._gate(client, workspace, event_id="ev-2", client="oadev-gate/1")["allowed"] is True
        db.expire_all()
        h = db.execute(select(OadevTurnHold)).scalars().one()
        assert h.outcome == "resumed" and h.released_at is not None
        wake = [e for e in _events_for(client, workspace, "agent-alpha")[before:]
                if e["metadata"]["oadev"].get("kind") == "turn_hold"]
        assert wake and wake[-1]["metadata"]["oadev"]["held_events"] == ["ev-1"]
        assert "routing.hold_resumed" in [a.action for a in db.execute(select(AuditLog)).scalars()]

    def test_rejection_discards_and_bit_is_never_held(self, client, workspace, db, people):
        _join(client, workspace, "bit")
        rid, aid = self._waiting(client, workspace, db)
        assert self._gate(client, workspace, agent="bit", event_id="ev-b")["allowed"] is True
        self._gate(client, workspace, event_id="ev-1")
        client.post(f"/v1/approvals/{aid}/reject", json={"network": workspace["id"]}, headers=_bearer("adam", workspace))
        _get(client, workspace, rid)
        db.expire_all()
        holds = db.execute(select(OadevTurnHold)).scalars().all()
        assert [(h.agent_name, h.outcome) for h in holds] == [("agent-alpha", "discarded")]

    def test_fail_open_is_reported_on_the_next_call(self, client, workspace, db, people):
        _setup(client, workspace)
        g = self._gate(client, workspace, client="oadev-gate/1", unreachable_since="2026-11-25T10:00:00Z", passed=3)
        assert g["allowed"] is True
        row = db.execute(select(AuditLog).where(AuditLog.action == "routing.turn_gate_fail_open")).scalars().one()
        assert row.diff["passed"] == [None, 3] and row.actor_label == "openagents:agent-alpha"
