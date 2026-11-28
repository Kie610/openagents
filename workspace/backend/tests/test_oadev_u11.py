# -*- coding: utf-8 -*-
"""OAdev fork — U11-5: a project's icon ({emoji, color}) and its short rail label (k017)."""

from tests.test_visibility import _bearer, _tok, people  # noqa: F401
from tests.test_oadev_reminders import _setup


def _patch(client, ws, pid, body, who):
    return client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], **body}, headers=who)


def test_project_icon_and_label_are_set_shown_and_cleared(client, workspace, db, people):
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    r = _patch(client, ws, pid, {"icon": {"emoji": "🛠", "color": "#2D7D46"}, "label": " OA改造 "}, adam)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["icon"] == {"emoji": "🛠", "color": "#2d7d46"} and r.json()["data"]["label"] == "OA改造"
    # the rail (list), the sidebar head and the overview read the same
    listed = {p["id"]: p for p in client.get("/v1/projects", params={"network": ws["id"]}, headers=adam).json()["data"]["projects"]}[pid]
    side = client.get(f"/v1/projects/{pid}/sidebar", params={"network": ws["id"]}, headers=adam).json()["data"]["project"]
    row = {x["project_id"]: x for x in client.get("/v1/oadev/overview", params={"network": ws["id"]}, headers=adam).json()["data"]["rows"]}[pid]
    assert listed["icon"]["emoji"] == side["icon"]["emoji"] == row["icon"]["emoji"] == "🛠" and side["label"] == "OA改造"
    # wrong shapes are refused
    for bad in ({"icon": {"emoji": "a b", "color": "#123456"}}, {"icon": {"emoji": "🛠", "color": "red"}},
                {"icon": {"emoji": "🛠", "color": "#123456", "x": 1}}, {"label": "あ" * 13}):
        assert _patch(client, ws, pid, bad, adam).status_code == 400, bad
    # null / "" go back to the defaults
    r = _patch(client, ws, pid, {"icon": None, "label": ""}, adam).json()["data"]
    assert r["icon"] is None and r["label"] is None


def test_project_folders_are_personal_and_checked(client, workspace, people):
    """U11-6: the rail's folders are the person's own setting (oadev_project_folders), like Discord's server folders."""
    from tests.test_personal_settings import _get, _put
    ws = workspace
    mia, adam = _bearer("mia", ws), _bearer("adam", ws)
    good = {"folders": [{"id": "f1", "name": "UI 系", "collapsed": True, "projects": ["p-a", "p-b"]}], "order": ["f:f1", "p:p-c"]}
    assert _put(client, ws, mia, good, key="oadev_project_folders").status_code == 200
    assert _get(client, ws, mia, key="oadev_project_folders").json()["data"]["value"] == good
    assert _get(client, ws, adam, key="oadev_project_folders").json()["data"]["value"] is None   # another person's rail is theirs
    for bad in ({"folders": [{"id": "f1", "name": "", "projects": []}]},                                        # no name
                {"folders": [{"id": "f1", "name": "a", "projects": ["p"]}, {"id": "f2", "name": "b", "projects": ["p"]}]},  # in two folders
                {"folders": [{"id": "f1", "name": "a"}, {"id": "f1", "name": "b"}]},                            # the same id twice
                {"folders": [], "order": ["x:1"]}, {"folders": [], "extra": 1}):
        assert _put(client, ws, mia, bad, key="oadev_project_folders").status_code == 400, bad
