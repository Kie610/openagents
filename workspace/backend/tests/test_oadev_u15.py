# -*- coding: utf-8 -*-
"""OAdev fork — U15 (Kie 2026-11-29): reactions on agents' posts; threads say they were made."""

from sqlalchemy import select

from app.models import EventRecord, MessageReaction
from tests.test_visibility import _bearer, _create_thread, no_push, people  # noqa: F401


def test_an_agents_chat_post_takes_reactions_but_a_system_notice_does_not(client, workspace, people, db):
    _create_thread(client, workspace, name="react-agents", by="mia", visibility="public")
    for mid, source, mtype in [("agent-msg", "openagents:agent-alpha", "chat"), ("sys-msg", "system:projects", "chat"),
                               ("agent-status", "openagents:agent-alpha", "status")]:
        db.add(EventRecord(id=mid, network_id=workspace["id"], type="workspace.message.posted", source=source,
                           target="channel/react-agents", payload={"content": "hi", "message_type": mtype}, timestamp=1))
    db.commit()
    url = f"/v1/reactions/agent-msg?network={workspace['id']}"
    r = client.put(url, headers=_bearer("adam"), json={"emoji": "🎉", "active": True})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == [{"emoji": "🎉", "count": 1, "mine": True}]
    for mid in ("sys-msg", "agent-status"):
        assert client.put(f"/v1/reactions/{mid}?network={workspace['id']}", headers=_bearer("adam"),
                          json={"emoji": "🎉", "active": True}).status_code == 404
    q = client.post(f"/v1/reactions/query?network={workspace['id']}", headers=_bearer("adam"),
                    json={"ids": ["agent-msg", "sys-msg"]}).json()["data"]
    assert set(q) == {"agent-msg"}
    # a reaction wakes nobody: no new post
    assert len(db.execute(select(EventRecord).where(EventRecord.type == "workspace.message.posted")).scalars().all()) == 3
    assert len(db.execute(select(MessageReaction)).scalars().all()) == 1
