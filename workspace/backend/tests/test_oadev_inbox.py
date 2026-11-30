# -*- coding: utf-8 -*-
"""OAdev fork — U2: the person's inbox (contract: prototype 13 §6) and the home summary."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import NotificationRecord
from app.oadev.models import ProjectTask, UsageRecord

from tests.test_visibility import _bearer, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task, _tact


def _inbox(client, ws, who="adam", **q):
    return client.get("/v1/oadev/inbox", params={"network": ws["id"], **q}, headers=_bearer(who, ws))


def _data(client, ws, who="adam", **q):
    r = _inbox(client, ws, who, **q)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _ids(d):
    return [i["id"] for i in d["items"]]


def test_people_only(client, workspace, people):
    ws = workspace
    _setup(client, ws)
    assert client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=_tok(ws)).status_code == 403
    assert client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=_agent(ws)).status_code == 403
    assert client.get("/v1/oadev/home/summary", params={"network": ws["id"]}, headers=_agent(ws)).status_code == 403
    assert _inbox(client, ws, kind="nope").status_code == 400


def test_acceptance_is_only_for_the_assignee_and_stall_is_a_mark(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    t = _task(client, ws, _bearer("adam", ws), pid, mia_mid, title="mia に依頼").json()["data"]["task"]["id"]
    mia = _data(client, ws, "mia")
    assert f"acceptance:{t}" in _ids(mia)
    item = next(i for i in mia["items"] if i["id"] == f"acceptance:{t}")
    assert item["summary"]["what"] == "mia に依頼" and item["ref"]["task_id"] == t and item["stalled"] is False
    assert {a["name"] for a in item["actions"]} >= {"accept", "decline"}
    assert f"acceptance:{t}" not in _ids(_data(client, ws, "adam"))      # adam cannot accept mia's task
    # it stalls: mia still gets one row (acceptance, marked stalled); adam (owner) gets the stall row
    row = db.get(ProjectTask, t)
    row.last_transition_at = datetime.now(timezone.utc) - timedelta(days=10)
    db.commit()
    mia = _data(client, ws, "mia")
    rows = [i for i in mia["items"] if i["ref"].get("task_id") == t]
    assert len(rows) == 1 and rows[0]["kind"] == "acceptance" and rows[0]["stalled"] is True
    adam = _data(client, ws, "adam")
    assert f"stall:{t}" in _ids(adam)
    # accepting it takes it off mia's list
    assert _tact(client, ws, _bearer("mia", ws), pid, t, "accept").status_code == 200
    assert f"acceptance:{t}" not in _ids(_data(client, ws, "mia"))


def test_verification_and_final_check_one_row_per_task(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha = _agent(ws)
    assert _tact(client, ws, alpha, pid, parent, "start").status_code == 200
    r = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "下調べ", "member_id": alpha_mid}], final_check="person")
    assert r.status_code == 200, r.text
    child = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, alpha, pid, child, start_from="accepted")
    adam = _data(client, ws, "adam")
    item_id = _item(_plan(client, ws, pid, parent), "a")["id"]
    assert f"verification:{item_id}" in _ids(adam)                      # adam (owner) can verify; alpha did the work
    assert all(i["kind"] != "verification" for i in _data(client, ws, "mia")["items"])   # mia cannot
    assert _verify(client, ws, _bearer("adam", ws), pid, child, "accepted").status_code == 200
    adam = _data(client, ws, "adam")
    did = _plan(client, ws, pid, parent)["current"]["id"]
    assert f"verification:{item_id}" not in _ids(adam)
    assert f"final_check:{did}" in _ids(adam)
    # one row for the parent task, even though its final check is also an upstream approval
    assert sum(1 for i in adam["items"] if i["ref"].get("task_id") == parent) == 1
    fc = next(i for i in adam["items"] if i["id"] == f"final_check:{did}")
    assert fc["ref"]["approval_id"] and not any(i["id"] == f"approval:{fc['ref']['approval_id']}" for i in adam["items"])


def _drop_setup_notices(db):
    """N2 tells a person they were added; these older tests count only what they create."""
    from app.oadev import infonotes
    db.query(NotificationRecord).filter(NotificationRecord.kind.in_(infonotes.KINDS)).delete(synchronize_session=False)
    db.commit()


def test_mentions_counts_filters_and_cursor(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    _drop_setup_notices(db)
    for n in range(3):
        _task(client, ws, _bearer("adam", ws), pid, mia_mid, title=f"依頼 {n}")
    db.add(NotificationRecord(id=str(uuid.uuid4()), workspace_id=ws["id"], created_by="openagents:agent-alpha",
                              title="mia さんへ", message="@mia 見てください", kind="mention",
                              recipient_email="mia@acme.test", channel_name="proj-brief"))
    db.commit()
    d = _data(client, ws, "mia")
    c = d["counts"]
    assert c["total"] == len(d["items"]) == 4
    assert c["by_kind"]["acceptance"] == 3 and c["by_kind"]["mention"] == 1
    assert c["by_project"][pid] == 4 and sum(c["by_kind"].values()) == c["total"]
    m = _data(client, ws, "mia", kind="mention")
    assert [i["kind"] for i in m["items"]] == ["mention"] and m["counts"] == c          # counts are before filters
    assert m["items"][0]["summary"]["excerpt"].startswith("@mia")
    waits = [i["waiting_since"] for i in d["items"]]
    assert waits == sorted(waits)                                                       # oldest wait first
    seen, cursor = [], None
    while True:
        page = _data(client, ws, "mia", limit=1, **({"cursor": cursor} if cursor else {}))
        seen += _ids(page)
        cursor = page["cursor"]
        if not cursor:
            break
    assert seen == _ids(d)
    assert _inbox(client, ws, "mia", cursor="garbage!").status_code == 400


def test_home_summary(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    since = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    t = _task(client, ws, _bearer("adam", ws), pid, mia_mid, title="すぐ終わる").json()["data"]["task"]["id"]
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _bearer("mia", ws), pid, t, a).status_code == 200
    db.add(UsageRecord(workspace_id=ws["id"], agent_name="agent-alpha", source="claude-code", external_id="u-1",
                       input_tokens=1000, output_tokens=200, reported_cost_usd=0.5, occurred_at=datetime.now(timezone.utc),
                       reported_by="test"))
    db.commit()
    d = client.get("/v1/oadev/home/summary", params={"network": ws["id"], "since": since}, headers=_bearer("adam", ws)).json()["data"]
    assert d["completed"]["count"] == 1 and d["completed"]["items"][0]["title"] == "すぐ終わる"
    assert d["cost"]["input_tokens"] == 1000 and d["cost"]["output_tokens"] == 200 and d["cost"]["reported_usd"] == 0.5
    later = client.get("/v1/oadev/home/summary", params={"network": ws["id"], "since": datetime.now(timezone.utc).isoformat()},
                       headers=_bearer("adam", ws)).json()["data"]
    assert later["completed"]["count"] == 0 and later["cost"]["records"] == 0


def test_home_seen_is_kept_in_the_ui_setting(client, workspace, people):
    ws = workspace
    put = lambda v: client.put("/v1/personal-settings/oadev_ui", json={"network": ws["id"], "value": v}, headers=_bearer("mia", ws))  # noqa: E731
    assert put({"shell": "new", "home_seen_at": "2026-11-27T00:00:00+00:00"}).status_code == 200
    assert put({"home_seen_at": "2026-11-27T01:00:00+00:00"}).status_code == 200
    assert put({"home_seen_at": 5}).status_code == 400
    assert put({"shell": "new", "other": 1}).status_code == 400
    assert put({}).status_code == 400


def test_home_summary_window_for_the_daily_tab(client, workspace, db, people):
    """Home v2: the daily tab asks the same summary for today and for yesterday (since < at <= until)."""
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    ids = []
    for title in ("昨日の作業", "今日の作業"):
        t = _task(client, ws, adam, pid, mia_mid, title=title).json()["data"]["task"]["id"]
        for a in ("accept", "start", "complete"):
            assert _tact(client, ws, mia, pid, t, a).status_code == 200
        ids.append(t)
    now = datetime.now(timezone.utc)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yday = db.get(ProjectTask, ids[0])
    yday.completed_at = today0 - timedelta(hours=3)
    db.add(UsageRecord(workspace_id=ws["id"], agent_name="agent-alpha", source="claude-code", external_id="u-y",
                       input_tokens=70, output_tokens=7, occurred_at=today0 - timedelta(hours=2), reported_by="test"))
    db.commit()
    q = {"network": ws["id"]}
    today = client.get("/v1/oadev/home/summary", params={**q, "since": today0.isoformat()}, headers=adam).json()["data"]
    yesterday = client.get("/v1/oadev/home/summary", params={**q, "since": (today0 - timedelta(days=1)).isoformat(),
                                                             "until": today0.isoformat()}, headers=adam).json()["data"]
    assert [i["title"] for i in today["completed"]["items"]] == ["今日の作業"]
    assert [i["title"] for i in yesterday["completed"]["items"]] == ["昨日の作業"]
    assert yesterday["cost"]["input_tokens"] == 70 and today["cost"]["input_tokens"] == 0
    assert yesterday["until"].startswith(today0.isoformat()[:19])
    # limit, and a window that runs backwards
    assert client.get("/v1/oadev/home/summary", params={**q, "since": today0.isoformat(), "limit": 1}, headers=adam).json()["data"]["completed"]["count"] == 1
    bad = client.get("/v1/oadev/home/summary", params={**q, "since": today0.isoformat(), "until": (today0 - timedelta(days=1)).isoformat()}, headers=adam)
    assert bad.status_code == 400
