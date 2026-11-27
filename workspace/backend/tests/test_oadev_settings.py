# -*- coding: utf-8 -*-
"""OAdev fork — U7: the settings screens read can_manage from the API instead of judging rights themselves."""

from tests.test_visibility import _bearer, _join, no_push, people  # noqa: F401
from tests.test_oadev_reminders import _setup
from tests.test_oadev_templates_envs import _tmpl


def _flag(client, ws, headers, url):
    r = client.get(url, params={"network": ws["id"]}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]["can_manage"]


def test_settings_reads_say_who_may_change(client, workspace, people):
    ws = workspace
    _setup(client, ws)
    _join(client, ws, "bit")
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    bit = {"X-Workspace-Token": ws["token"], "X-Agent-Name": "bit"}
    t = _tmpl(client, ws, adam, "decomposition", {"items": [{"key": "a", "title": "下調べ", "assignee": "self"}]})
    assert t.status_code == 200, t.text
    tid = t.json()["data"]["template"]["id"]
    e = client.post("/v1/oadev/envs", json={"network": ws["id"], "name": "検証機", "kind": "vm"}, headers=adam)
    assert e.status_code == 200, e.text
    eid = e.json()["data"]["env"]["id"]
    for url in ("/v1/oadev/templates", f"/v1/oadev/templates/{tid}", "/v1/oadev/envs", f"/v1/oadev/envs/{eid}", "/v1/oadev/skills"):
        assert _flag(client, ws, adam, url) is True, url       # a signed-in admin
        assert _flag(client, ws, bit, url) is True, url        # bit (the proxy agent)
        assert _flag(client, ws, mia, url) is False, url       # a member reads only
    # the flag says what the write routes do
    assert _tmpl(client, ws, mia, "decomposition", {"items": []}).status_code == 403
    assert client.patch(f"/v1/oadev/envs/{eid}", json={"network": ws["id"], "note": "x"}, headers=mia).status_code == 403
    # principals: people who are admins only; the list itself is closed to others
    assert client.get("/v1/oadev/principals", params={"network": ws["id"]}, headers=mia).status_code == 403
    assert client.get("/v1/oadev/principals", params={"network": ws["id"]}, headers=adam).status_code == 200
