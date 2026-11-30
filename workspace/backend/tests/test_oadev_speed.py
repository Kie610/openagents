# -*- coding: utf-8 -*-
"""OAdev fork — speed-up (Kie 2026-11-30): the project list is built in a fixed number of queries.

It must say exactly what the one-by-one form (_serialize) says, for an owner and for a plain member."""
from sqlalchemy import event

from tests.conftest import engine
from app.oadev import projects_router as pr
from app.oadev.models import Project

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member


def test_the_list_says_what_each_project_says_in_few_queries(client, workspace, db, people):
    ws = workspace
    adam = _bearer("adam", ws)
    for n in range(6):
        p = client.post("/v1/projects", json={"network": ws["id"], "name": f"速さ {n}", "create_channels": True},
                        headers=adam).json()["data"]
        if n % 2:
            _add_member(client, ws, p["id"], "human", "mia@acme.test")
    client.post(f"/v1/projects/{p['id']}/close", json={"network": ws["id"]}, headers=adam)
    for who in ("adam", "mia"):
        calls = []
        listen = lambda *a, **k: calls.append(1)   # noqa: E731
        event.listen(engine, "before_cursor_execute", listen)
        try:
            got = client.get("/v1/projects", params={"network": ws["id"]}, headers=_bearer(who, ws)).json()["data"]["projects"]
        finally:
            event.remove(engine, "before_cursor_execute", listen)
        assert len(got) == 6
        assert 0 < len(calls) < 40, len(calls)                   # a fixed number, not ~10 per project
        db.expire_all()
        ctx, err = pr._load_view(db, ws["id"], _tok(ws)["X-Workspace-Token"], _bearer(who, ws)["Authorization"])
        assert err is None
        for row in got:
            one = pr._serialize(db, ctx, db.get(Project, row["id"]))
            for k in ("brief_channel", "notify_channel", "can_edit", "member_count", "channel_count", "status",
                      "notify_settings"):
                assert row[k] == one[k], (who, k, row[k], one[k])


def test_the_channel_index_says_what_each_sidebar_says_in_one_call(client, workspace, db, people):
    """Ctrl+K and 「その他」 read every project's channel names in one call instead of one sidebar per project."""
    ws = workspace
    adam = _bearer("adam", ws)
    pids = []
    for n in range(5):
        p = client.post("/v1/projects", json={"network": ws["id"], "name": f"索引 {n}", "create_channels": True},
                        headers=adam).json()["data"]
        pids.append(p["id"])
        if n % 2:
            _add_member(client, ws, p["id"], "human", "mia@acme.test")
    client.post(f"/v1/projects/{pids[-1]}/close", json={"network": ws["id"]}, headers=adam)
    for who in ("adam", "mia"):
        calls = []
        listen = lambda *a, **k: calls.append(1)   # noqa: E731
        event.listen(engine, "before_cursor_execute", listen)
        try:
            got = client.get("/v1/oadev/channel-index", params={"network": ws["id"]},
                             headers=_bearer(who, ws)).json()["data"]["projects"]
        finally:
            event.remove(engine, "before_cursor_execute", listen)
        assert 0 < len(calls) < 30, len(calls)                   # a fixed number, not one sidebar per project
        assert {p["id"] for p in got} >= set(pids)
        for row in got:
            if row["id"] not in pids:
                continue
            side = client.get(f"/v1/projects/{row['id']}/sidebar", params={"network": ws["id"]},
                              headers=_bearer(who, ws)).json()["data"]
            listed = [*side["pinned"], *[c for cat in side["categories"] for c in cat["channels"]],
                      *side["uncategorized"], *side.get("system", [])]
            assert row["name"] == side["project"]["name"]
            assert sorted({c["name"] for c in row["channels"]}) == sorted({c["name"] for c in listed}), (who, row["name"])
