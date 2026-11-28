# -*- coding: utf-8 -*-
"""OAdev fork — external resident agents (Kie 2026-11-28): an agent whose type is in OADEV_EXTERNAL_AGENT_TYPES
(default "muse", bit) has no heartbeat and is shown as 「外部・常駐」, never 「未接続」, and a mention of it is not
flagged as "will not start"."""

from app.models import WorkspaceMember
from tests.test_visibility import _bearer, _join, people  # noqa: F401
from tests.test_oadev_reminders import BRIEF, _setup


def _state(client, ws, pid, adam):
    c = client.get(f"/v1/projects/{pid}/member-candidates", params={"network": ws["id"]}, headers=adam).json()["data"]
    o = client.get("/v1/oadev/agent-presence", params={"network": ws["id"]}, headers=adam).json()["data"]
    p = client.get("/v1/oadev/routing/preview", params={"network": ws["id"], "channel": BRIEF, "content": "@agent-beta 見て"},
                   headers=adam).json()["data"]
    beta = {a["ref"]: a for a in c["agents"]}["agent-beta"]
    return beta, {a["name"]: a["state"] for a in o["agents"]}["agent-beta"], p["offline"]


def test_an_external_agent_is_external_everywhere_not_offline(client, workspace, db, people, monkeypatch):
    ws = workspace
    _join(client, ws, "agent-beta")
    pid, _, _ = _setup(client, ws)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-beta")
               .values(status="offline", last_heartbeat=None, agent_type="muse", owner_email="adam@acme.test"))   # adam may run it (candidates: Kie 2026-11-29)
    db.commit()
    adam = _bearer("adam", ws)
    beta, orb, offline = _state(client, ws, pid, adam)
    assert beta["presence"] == "external" and beta["connected"] is True   # the form does not say 「起動しません」
    assert orb == "external" and offline == []                            # no 「未接続のため起動しません」 chip
    # self-hosters choose the types; empty turns it off and the upstream heartbeat rule applies again
    monkeypatch.setenv("OADEV_EXTERNAL_AGENT_TYPES", "")
    beta, orb, offline = _state(client, ws, pid, adam)
    assert beta["presence"] == "offline" and beta["connected"] is False and orb == "offline" and offline == ["agent-beta"]
    monkeypatch.setenv("OADEV_EXTERNAL_AGENT_TYPES", "codex, Muse")
    assert _state(client, ws, pid, adam)[0]["presence"] == "external"
