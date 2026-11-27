# -*- coding: utf-8 -*-
"""OAdev fork — U1: the composer's recipient preview (read-only, before sending).

The preview uses the delivery's own functions; these tests post for real and
check that the delivery result (GET /v1/oadev/routing/{event_id}) wakes exactly
the agents the preview named, case by case."""

from sqlalchemy import select

from app.models import Channel, ChannelMember

from tests.test_visibility import _bearer, _join, _make_private, no_push, people  # noqa: F401
from tests.test_oadev_reminders import BRIEF, _setup
from tests.test_oadev_tasks import _task


def _preview(client, ws, content="", who="adam", channel=BRIEF):
    return client.get("/v1/oadev/routing/preview", params={"network": ws["id"], "channel": channel, "content": content},
                      headers=_bearer(who, ws))


def _post_and_route(client, ws, content, channel=BRIEF):
    r = client.post("/v1/events", json={"type": "workspace.message.posted", "source": "human:adam",
                    "target": f"channel/{channel}", "network": ws["id"],
                    "payload": {"content": content, "message_type": "chat"}}, headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    ev = r.json()["data"]["id"]
    return client.get(f"/v1/oadev/routing/{ev}?network={ws['id']}", headers=_bearer("adam", ws)).json()["data"]


def _same(client, ws, content):
    p = _preview(client, ws, content).json()["data"]
    d = _post_and_route(client, ws, content)
    assert p["certain"] is True, p
    assert sorted(p["targets"]) == sorted(d["target_agents"]), (content, p, d)
    return p, d


def _share_agents(client, ws):
    """Let adam use both agents (an explicit agent grant), as a shared team agent would be."""
    for agent in ("agent-alpha", "agent-beta"):
        _make_private(client, ws, agent, "adam")   # adam owns them, so adam may grant
        r = client.post("/v1/grants", json={"network": ws["id"], "resource_kind": "agent", "resource_id": agent,
                                            "grantee_kind": "human", "grantee_id": "adam@acme.test", "rights": ["act"]},
                        headers=_bearer("adam", ws))
        assert r.status_code in (200, 201), r.text


def _channel_with_two_agents(client, ws, db):
    _join(client, ws, "agent-beta")
    pid, alpha_mid, _ = _setup(client, ws)
    ch = db.execute(select(Channel).where(Channel.name == BRIEF)).scalar_one()
    db.add(ChannelMember(channel_id=ch.id, agent_name="agent-alpha"))
    db.add(ChannelMember(channel_id=ch.id, agent_name="agent-beta"))
    db.commit()
    return pid, alpha_mid, ch


def test_mentions_follow_upstream_access(client, workspace, db, people):
    """A person may only wake agents they may use in this channel (upstream request_access)."""
    ws = workspace
    _channel_with_two_agents(client, ws, db)
    p = _preview(client, ws, "@agent-beta 見てください").json()["data"]
    d = _post_and_route(client, ws, "@agent-beta 見てください")
    assert sorted(p["targets"] or []) == sorted(d["target_agents"])
    if not d["target_agents"]:   # the default in this workspace: personal agents are not shared
        assert p["blocked"] == ["agent-beta"]


def test_preview_matches_the_delivery(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, ch = _channel_with_two_agents(client, ws, db)
    _share_agents(client, ws)

    p, _ = _same(client, ws, "@agent-beta 見てください")
    assert p["rule"] == "mention" and p["targets"] == ["agent-beta"]
    p, _ = _same(client, ws, "確認お願いします@agent-alpha")          # CJK without a space, as upstream parses it
    assert p["targets"] == ["agent-alpha"]
    p, _ = _same(client, ws, "@agents みんなへ")
    assert sorted(p["targets"]) == ["agent-alpha", "agent-beta"] and p["rule"] == "all_agents"
    # proactive, two agents, no mention, no router: prototype 8 suppresses the fallback → nobody
    p, d = _same(client, ws, "誰か見て")
    assert p["targets"] == [] and p["rule"] == "fallback_suppressed" and d["woke_nobody"] is True
    # code and e-mail are not mentions (same parser as the delivery)
    p = _preview(client, ws, "`@agent-beta` と a@agent-beta.example").json()["data"]
    assert p["rule"] != "mention"

    # passive project channel: the fork's fill-in (one agent holds an unfinished task here)
    ch.response_mode = "passive"
    db.commit()
    _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="ここで作業", channel=BRIEF)
    p, _ = _same(client, ws, "続きをお願い")
    assert p["targets"] == ["agent-alpha"] and p["rule"] == "task"


def test_preview_is_read_only_and_checked(client, workspace, db, people):
    ws = workspace
    _channel_with_two_agents(client, ws, db)
    assert _preview(client, ws, "x", channel="no-such").status_code == 404
    before = client.get(f"/v1/events?network={ws['id']}&channel={BRIEF}&limit=200", headers=_bearer("adam", ws)).json()["data"]["events"]
    _preview(client, ws, "@agent-beta 送らない")
    after = client.get(f"/v1/events?network={ws['id']}&channel={BRIEF}&limit=200", headers=_bearer("adam", ws)).json()["data"]["events"]
    assert len(after) == len(before)
