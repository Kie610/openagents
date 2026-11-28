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


def _brief_post(client, ws, adam, text):
    from tests.test_oadev_reminders import BRIEF
    r = client.post("/v1/events", json={"type": "workspace.message.posted", "source": "human:adam@acme.test", "target": f"channel/{BRIEF}",
                                        "network": ws["id"], "payload": {"content": text, "sender_name": "Adam"}}, headers=adam)
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"], BRIEF


def test_a_new_thread_is_announced_in_the_parent_and_knows_its_root(client, workspace, db, people):
    from app.models import Channel
    from tests.test_oadev_reminders import _setup
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    root_id, brief = _brief_post(client, ws, adam, "スレッドの元になる投稿")
    parent = db.execute(select(Channel).where(Channel.name == brief)).scalar_one()
    r = client.post(f"/v1/oadev/channels/{parent.id}/threads", json={"network": ws["id"], "root_event_id": root_id, "title": "相談の続き"}, headers=adam)
    assert r.status_code == 200, r.text
    th = r.json()["data"]["thread"]
    assert th["title"] == "相談の続き" and r.json()["data"]["created"] is True
    # the parent channel says a thread was made (a system notice that wakes nobody)
    notes = [e for e in db.execute(select(EventRecord).where(EventRecord.target == f"channel/{brief}", EventRecord.source == "system:threads")).scalars()]
    assert len(notes) == 1
    n = notes[0]
    assert "相談の続き" in n.payload["content"] and n.metadata_["target_agents"] == ["__no_response__"]
    assert n.metadata_["oadev"]["kind"] == "thread.created" and n.metadata_["oadev"]["thread"]["name"] == th["name"]
    # a second create returns the same thread and announces nothing
    again = client.post(f"/v1/oadev/channels/{parent.id}/threads", json={"network": ws["id"], "root_event_id": root_id}, headers=adam).json()["data"]
    assert again["created"] is False
    assert db.execute(select(EventRecord).where(EventRecord.source == "system:threads")).scalars().all().__len__() == 1
    # the thread's root post, for its top
    root = client.get(f"/v1/oadev/threads/{th['id']}/root", params={"network": ws["id"]}, headers=adam).json()["data"]
    assert root["root"]["id"] == root_id and root["root"]["payload"]["content"] == "スレッドの元になる投稿" and root["parent"]["name"] == brief
    # the sidebar's thread entry carries its root post
    side = client.get(f"/v1/projects/{pid}/sidebar", params={"network": ws["id"]}, headers=adam).json()["data"]
    threads = [t for c in side.get("pinned", []) + [x for cat in side["categories"] for x in cat["channels"]] + side["uncategorized"] for t in c["threads"]]
    assert {t["name"]: t["root_event_id"] for t in threads}[th["name"]] == root_id
