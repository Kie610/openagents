# -*- coding: utf-8 -*-
"""OAdev fork — notify redesign N1 (2026-11-30): one count for every badge, the inbox in three sections, read
mentions, and no approving one's own plan.

Kie: an ordinary notice is a blue dot (no number), something that needs this person is a red count, red wins.
Only a reminded / escalated stall is red; a read notice leaves the list after 30 days."""
from datetime import datetime, timedelta, timezone

from app.models import NotificationRecord
from app.oadev import signals as sig
from app.oadev.models import ProjectTask

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _parent
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task, _tact
from tests.test_oadev_inbox import _drop_setup_notices


def _inbox(client, ws, who, **q):
    r = client.get("/v1/oadev/inbox", params={"network": ws["id"], **q}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _signals(client, ws, who):
    r = client.get("/v1/oadev/signals", params={"network": ws["id"]}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _mention(db, ws, to, title="Adam mentioned you in 全体", read_at=None):
    n = NotificationRecord(workspace_id=ws["id"], created_by="human:adam@acme.test", title=title, message="hi",
                           recipient_email=to, kind="mention", channel_name="general",
                           is_read=read_at is not None, read_at=read_at)
    db.add(n)
    db.commit()
    return n.id


def test_red_is_what_you_press_blue_is_a_notice_and_red_wins(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    tid = _task(client, ws, adam, pid, mia_mid, title="受諾してほしい").json()["data"]["task"]["id"]
    s = _signals(client, ws, "mia")
    assert s["home"]["red"] == 1 and s["projects"][pid]["red"] == 1 and s["tasks"][tid]["red"] == 1
    assert s["sections"]["action"] == 1 and s["kinds"]["acceptance"] == 1
    # a mention is blue: a flag, no number; red stays the count
    _mention(db, ws, "mia@acme.test")
    s = _signals(client, ws, "mia")
    assert s["home"] == {"red": 1, "blue": True}
    rows = _inbox(client, ws, "mia")
    mention = next(i for i in rows["items"] if i["kind"] == "mention")
    assert mention["level"] == "info" and mention["section"] == "info" and mention["read"] is False
    assert mention["summary"]["what"].startswith("Adam があなたを呼びました")          # Japanese, no "mentioned you"
    assert rows["counts"]["signals"]["home"] == s["home"]                           # one count, two readers


def test_a_plain_stall_is_blue_a_reminded_one_is_red(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    tid = _task(client, ws, adam, pid, mia_mid, title="止まっている").json()["data"]["task"]["id"]
    assert _tact(client, ws, _bearer("mia", ws), pid, tid, "accept").status_code == 200
    assert _tact(client, ws, _bearer("mia", ws), pid, tid, "start").status_code == 200
    t = db.get(ProjectTask, tid)
    t.last_transition_at = datetime.now(timezone.utc) - timedelta(days=3)
    db.commit()
    row = next(i for i in _inbox(client, ws, "mia")["items"] if i["ref"].get("task_id") == tid)
    assert row["kind"] == "stall" and row["level"] == "info" and row["section"] == "stopped"
    assert _signals(client, ws, "mia")["home"] == {"red": 0, "blue": True}
    t = db.get(ProjectTask, tid)
    t.remind_count = 1                                  # a reminder went out (Kie: only then is it red)
    db.commit()
    row = next(i for i in _inbox(client, ws, "mia")["items"] if i["ref"].get("task_id") == tid)
    assert row["level"] == "action" and row["section"] == "action" and row["reminded"] is True
    assert _signals(client, ws, "mia")["home"]["red"] == 1


def test_read_notices_stay_listed_for_thirty_days_without_colour(client, workspace, db, people):
    ws = workspace
    _setup(client, ws)
    _drop_setup_notices(db)
    now =datetime.now(timezone.utc)
    fresh = _mention(db, ws, "mia@acme.test", read_at=now - timedelta(days=1))
    old = _mention(db, ws, "mia@acme.test", read_at=now - timedelta(days=sig.READ_INFO_KEEP_DAYS + 1))
    unread = _mention(db, ws, "mia@acme.test")
    data = _inbox(client, ws, "mia")
    ids = [i["id"] for i in data["items"] if i["kind"] == "mention"]
    assert f"mention:{unread}" in ids and f"mention:{fresh}" in ids and f"mention:{old}" not in ids
    assert ids.index(f"mention:{unread}") < ids.index(f"mention:{fresh}")           # read ones last
    assert data["counts"]["by_kind"]["mention"] == 1 and data["counts"]["signals"]["home"]["blue"] is True
    # reading it (upstream's read route) takes the blue away
    r = client.patch(f"/v1/notifications/{unread}/read", params={"network": ws["id"]}, headers=_bearer("mia", ws))
    assert r.status_code == 200, r.text
    assert _signals(client, ws, "mia")["home"] == {"red": 0, "blue": False}


def test_the_sections_come_in_order(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    _mention(db, ws, "mia@acme.test")
    _task(client, ws, adam, pid, mia_mid, title="受諾")
    secs = [i["section"] for i in _inbox(client, ws, "mia")["items"]]
    assert secs == sorted(secs, key=lambda s: {"action": 0, "stopped": 1, "info": 2}[s])
    only = _inbox(client, ws, "mia", section="info")["items"]
    assert only and all(i["section"] == "info" for i in only)


def test_nobody_is_offered_the_approval_of_their_own_plan(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, mia_mid = _parent(client, ws, db)
    adam = _bearer("adam", ws)
    r = _decompose(client, ws, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}],
                   confirmation="person")
    assert r.status_code == 200, r.text
    aid = r.json()["data"]["decomposition"]["approval"]["id"]
    d = client.get(f"/v1/projects/{pid}/tasks/{parent}?network={ws['id']}", headers=adam).json()["data"]
    assert "approve_plan" not in {a["name"] for a in d["actions"]}
    assert {"name": "approve_plan", "reason_code": "self_plan"} in d["blocked"]
    assert not [i for i in _inbox(client, ws, "adam")["items"] if i["ref"].get("approval_id") == aid]
    r = client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=adam)
    assert r.status_code == 403 and "proposed" in r.text


def test_the_totals_follow_the_project_filter_the_badges_do_not(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    _task(client, ws, adam, pid, mia_mid, title="こちら")
    other = client.post("/v1/projects", json={"network": ws["id"], "name": "別のプロジェクト"}, headers=adam).json()["data"]["id"]
    om = client.post(f"/v1/projects/{other}/members", json={"network": ws["id"], "kind": "human", "ref": "mia@acme.test"},
                     headers=adam).json()["data"]["members"]
    _task(client, ws, adam, other, [m for m in om if m["ref"] == "mia@acme.test"][0]["id"], title="あちら")
    _drop_setup_notices(db)
    whole = _inbox(client, ws, "mia")["counts"]
    one = _inbox(client, ws, "mia", project=pid)["counts"]
    assert whole["total"] == 2 and one["total"] == 1 and one["by_kind"]["acceptance"] == 1
    assert one["workspace_total"] == 2 and one["signals"]["home"]["red"] == 2
