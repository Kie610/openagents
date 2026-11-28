# -*- coding: utf-8 -*-
"""OAdev fork — U16 (Kie 2026-11-29, case B): the order of a project's uncategorized channels is kept (k018)."""

from tests.test_visibility import _bearer, no_push, people  # noqa: F401
from tests.test_oadev_reminders import _setup


def _loose(client, ws, pid, who):
    s = client.get(f"/v1/projects/{pid}/sidebar", params={"network": ws["id"]}, headers=who).json()["data"]
    return [c["title"] or c["name"] for c in s["uncategorized"]], s


def test_the_uncategorized_order_is_kept_and_new_channels_follow(client, workspace, db, people):
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    ids = {}
    for t in ("c1", "c2", "c3"):
        r = client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": t}, headers=adam)
        assert r.status_code == 200, r.text
        ids[t] = r.json()["data"]["channel"]["id"]
    before, side = _loose(client, ws, pid, adam)
    assert [x for x in before if x in ids] == ["c1", "c2", "c3"]          # automatic: by name after brief / notification
    others = [c["id"] for c in side["uncategorized"] if c["id"] not in ids.values()]
    want = [ids["c3"], ids["c1"]] + others + [ids["c2"]]
    r = client.put(f"/v1/projects/{pid}/categories/order", json={"network": ws["id"], "categories": [], "uncategorized": want}, headers=adam)
    assert r.status_code == 200, r.text
    after, _ = _loose(client, ws, pid, adam)
    assert [x for x in after if x in ids] == ["c3", "c1", "c2"]
    # a new channel the order does not know yet comes after the arranged ones
    client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": "c0"}, headers=adam)
    later, _ = _loose(client, ws, pid, adam)
    assert later[-1] == "c0" and [x for x in later if x in ids] == ["c3", "c1", "c2"]
    # leaving the list out keeps the stored order
    r = client.put(f"/v1/projects/{pid}/categories/order", json={"network": ws["id"], "categories": []}, headers=adam)
    assert r.status_code == 200
    assert [x for x in _loose(client, ws, pid, adam)[0] if x in ids] == ["c3", "c1", "c2"]


def test_the_uncategorized_list_takes_only_channels_outside_categories(client, workspace, db, people):
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    a = client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": "a"}, headers=adam).json()["data"]["channel"]["id"]
    cat = client.post(f"/v1/projects/{pid}/categories", json={"network": ws["id"], "name": "C"}, headers=adam).json()["data"]["category"]["id"]
    bad = client.put(f"/v1/projects/{pid}/categories/order",
                     json={"network": ws["id"], "categories": [{"id": cat, "channels": [a]}], "uncategorized": [a]}, headers=adam)
    assert bad.status_code == 400
    dup = client.put(f"/v1/projects/{pid}/categories/order",
                     json={"network": ws["id"], "categories": [{"id": cat, "channels": []}], "uncategorized": [a, a]}, headers=adam)
    assert dup.status_code == 400
    # someone who may not edit the project cannot arrange it
    mia = _bearer("mia", ws)
    assert client.put(f"/v1/projects/{pid}/categories/order",
                      json={"network": ws["id"], "categories": [{"id": cat, "channels": []}], "uncategorized": [a]}, headers=mia).status_code in (403, 404)


def test_the_brief_and_notification_channels_sit_in_the_fixed_section_on_top(client, workspace, db, people):
    """U18 (Kie 2026-11-29): the brief channel and #通知 are in a fixed section, never in a category or arranged."""
    from app.oadev.models import Project
    ws = workspace
    adam = _bearer("adam", ws)
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "U18", "create_channels": True}, headers=adam)
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["id"]
    project = db.get(Project, pid)
    other = client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": "x"}, headers=adam).json()["data"]["channel"]["id"]
    cat = client.post(f"/v1/projects/{pid}/categories", json={"network": ws["id"], "name": "C"}, headers=adam).json()["data"]["category"]["id"]
    s = client.get(f"/v1/projects/{pid}/sidebar", params={"network": ws["id"]}, headers=adam).json()["data"]
    assert [c["id"] for c in s["pinned"]] == [project.brief_channel_id, project.notify_channel_id]
    assert s["pinned"][0]["brief"] and s["pinned"][1]["notify"]
    everywhere = [c["id"] for c in s["uncategorized"]] + [c["id"] for k in s["categories"] for c in k["channels"]]
    assert project.brief_channel_id not in everywhere and project.notify_channel_id not in everywhere and other in everywhere
    # an older screen that sends them in a category or among the uncategorized changes nothing for them
    r = client.put(f"/v1/projects/{pid}/categories/order", json={"network": ws["id"],
                   "categories": [{"id": cat, "channels": [project.brief_channel_id, other]}], "uncategorized": [project.notify_channel_id]}, headers=adam)
    assert r.status_code == 200, r.text
    s = r.json()["data"]
    assert [c["id"] for c in s["pinned"]] == [project.brief_channel_id, project.notify_channel_id]
    assert [c["id"] for c in s["categories"][0]["channels"]] == [other]
