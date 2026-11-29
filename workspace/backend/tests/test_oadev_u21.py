# -*- coding: utf-8 -*-
"""OAdev fork — U21 (Kie 2026-11-29, k019): a channel's pinned posts.

Shared in the channel; whoever may post pins and unpins (a member, an agent — not a viewer); at most 50 per
channel; no notice is posted; the list shows who pinned and when, newest first, each with its post."""
from app.models import EventRecord
from app.oadev import pins as pins_mod
from app.oadev.models import AuditLog

from tests.test_visibility import _bearer, _tok, people  # noqa: F401
from tests.test_oadev_reminders import BRIEF, _setup
from tests.test_oadev_auth import _say


def _pins(client, ws, headers, ch=BRIEF):
    r = client.get(f"/v1/oadev/channels/{ch}/pins?network={ws['id']}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _pin(client, ws, headers, eid, ch=BRIEF):
    return client.post(f"/v1/oadev/channels/{ch}/pins", json={"network": ws["id"], "event_id": eid}, headers=headers)


def _unpin(client, ws, headers, eid, ch=BRIEF):
    return client.delete(f"/v1/oadev/channels/{ch}/pins/{eid}?network={ws['id']}", headers=headers)


def test_pin_list_unpin_shared_in_the_channel(client, workspace, db, people):
    ws = workspace
    _setup(client, ws)
    adam, mia, vic = _bearer("adam", ws), _bearer("mia", ws), _bearer("vic", ws)
    e1, e2 = _say(client, ws, _tok(ws)), _say(client, ws, _tok(ws))
    before = db.query(EventRecord).filter(EventRecord.target == f"channel/{BRIEF}").count()
    r = _pin(client, ws, mia, e1)
    assert r.status_code == 200, r.text
    r = _pin(client, ws, adam, e2)
    data = r.json()["data"]
    assert data["limit"] == 50
    assert [p["event_id"] for p in data["pins"]] == [e2, e1]          # newest first
    assert data["pins"][1]["pinned_by"] == "mia@acme.test" and data["pins"][0]["pinned_by"] == "adam@acme.test"
    assert data["pins"][0]["event"]["id"] == e2 and data["pins"][0]["pinned_at"]
    # shared: another person sees the same pins; pinning twice changes nothing
    assert [p["event_id"] for p in _pins(client, ws, vic)["pins"]] == [e2, e1]
    assert len(_pin(client, ws, mia, e1).json()["data"]["pins"]) == 2
    # no notice was posted
    assert db.query(EventRecord).filter(EventRecord.target == f"channel/{BRIEF}").count() == before
    # a viewer may read but not pin; an agent may pin
    assert _pin(client, ws, vic, e1).status_code == 403
    assert _unpin(client, ws, vic, e1).status_code == 403
    assert _pin(client, ws, {**_tok(ws), "X-Agent-Name": "agent-alpha"}, e1).status_code == 200
    # unpin (anyone who may post, not only who pinned it)
    r = _unpin(client, ws, mia, e2)
    assert [p["event_id"] for p in r.json()["data"]["pins"]] == [e1]
    assert db.query(AuditLog).filter(AuditLog.action.in_(("message.pin", "message.unpin"))).count() == 3


def test_only_posts_of_this_channel_and_at_most_the_limit(client, workspace, db, people, monkeypatch):
    ws = workspace
    _setup(client, ws)
    mia = _bearer("mia", ws)
    assert _pin(client, ws, mia, "no-such-event").status_code == 404
    assert client.get(f"/v1/oadev/channels/no-such-channel/pins?network={ws['id']}", headers=mia).status_code == 404
    monkeypatch.setattr(pins_mod, "PIN_LIMIT", 2)
    ids = [_say(client, ws, _tok(ws)) for _ in range(3)]
    assert _pin(client, ws, mia, ids[0]).status_code == 200
    assert _pin(client, ws, mia, ids[1]).status_code == 200
    r = _pin(client, ws, mia, ids[2])
    assert r.status_code == 409, r.text
    assert _unpin(client, ws, mia, ids[0]).status_code == 200
    assert _pin(client, ws, mia, ids[2]).status_code == 200
