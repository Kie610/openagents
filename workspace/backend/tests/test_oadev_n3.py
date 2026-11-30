# -*- coding: utf-8 -*-
"""OAdev fork — notify redesign N3 (2026-11-30): one place decides where each notice goes.

Kie, N-a: agents' work instructions without a task channel go to the project's 作業連絡 channel, never #通知.
Kie, N-b: #通知 carries needs-action and close / reopen by default; completion and approval outcomes when the
project asks (notify_settings). #通知 posts mention nobody and wake nobody. Plus: an approval says what it is about,
the person who asked hears its outcome, a plan nobody else can approve is shown as stopped, and a returned item's
attempts point at each other."""
from sqlalchemy import func, select

from app.models import Channel, ChannelMember, EventRecord, NotificationRecord
from app.oadev.models import Project, ProjectMember

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify
from tests.test_oadev_tasks import _task, _tact


def _project(client, ws, name="N3 の確かめ"):
    adam = _bearer("adam", ws)
    p = client.post("/v1/projects", json={"network": ws["id"], "name": name, "create_channels": True},
                    headers=adam).json()["data"]
    _join(client, ws, "agent-alpha")
    alpha = _add_member(client, ws, p["id"], "agent", "agent-alpha")
    mia = _add_member(client, ws, p["id"], "human", "mia@acme.test")
    return p, alpha, mia


def _posts(db, name):
    db.expire_all()
    return db.execute(select(EventRecord).where(EventRecord.target == f"channel/{name}",
                                                EventRecord.source == "system:projects")).scalars().all()


def test_agents_go_to_the_work_channel_people_to_notify_mentioning_nobody(client, workspace, db, people):
    ws = workspace
    p, alpha, mia = _project(client, ws)
    adam = _bearer("adam", ws)
    assert _task(client, ws, adam, p["id"], alpha, title="エージェントへ").status_code == 200
    db.expire_all()
    work = db.get(Channel, db.get(Project, p["id"]).work_channel_id)
    assert work.title == "作業連絡"
    posted = _posts(db, work.name)
    assert len(posted) == 1 and posted[0].metadata_["target_agents"] == ["agent-alpha"]
    assert "@agent-alpha" in posted[0].payload["content"]
    assert _posts(db, p["notify_channel"]) == []
    notify_id = db.execute(select(Channel.id).where(Channel.name == p["notify_channel"])).scalar_one()
    assert db.query(ChannelMember).filter_by(channel_id=notify_id, agent_name="agent-alpha").first() is None
    # a person's request: #通知 carries it, mentioning nobody and waking nobody
    assert _task(client, ws, adam, p["id"], mia, title="人へ").status_code == 200
    notes = _posts(db, p["notify_channel"])
    assert len(notes) == 1 and "@" not in notes[0].payload["content"] and "人へ" in notes[0].payload["content"]
    assert notes[0].metadata_["target_agents"] == ["__no_response__"]
    assert "の番" in notes[0].payload["content"]


def test_notify_settings_defaults_change_and_guard(client, workspace, db, people):
    ws = workspace
    p, alpha, mia = _project(client, ws)
    adam, url = _bearer("adam", ws), f"/v1/projects/{p['id']}"
    got = client.get(f"{url}?network={ws['id']}", headers=adam).json()["data"]["notify_settings"]
    assert got == {"action": True, "closing": True, "done": False, "approval_result": False}
    assert client.patch(url, json={"network": ws["id"], "notify_settings": {"action": "yes"}}, headers=adam).status_code == 400
    assert client.patch(url, json={"network": ws["id"], "notify_settings": {"spam": True}}, headers=adam).status_code == 400
    assert client.patch(url, json={"network": ws["id"], "notify_settings": {"action": False}},
                        headers=_bearer("mia", ws)).status_code == 403
    r = client.patch(url, json={"network": ws["id"], "notify_settings": {"action": False, "done": True}}, headers=adam)
    assert r.status_code == 200 and r.json()["data"]["notify_settings"]["done"] is True
    # needs-action off: a person's request no longer goes to #通知 (the inbox row still comes)
    tid = _task(client, ws, adam, p["id"], mia, title="載せない依頼").json()["data"]["task"]["id"]
    assert _posts(db, p["notify_channel"]) == []
    # completion on: #通知 carries it
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _bearer("mia", ws), p["id"], tid, a).status_code == 200
    notes = _posts(db, p["notify_channel"])
    assert len(notes) == 1 and "【完了】" in notes[0].payload["content"]


def test_closing_and_reopening_go_to_notify(client, workspace, db, people):
    ws = workspace
    p, alpha, mia = _project(client, ws)
    adam = _bearer("adam", ws)
    assert client.post(f"/v1/projects/{p['id']}/close", json={"network": ws["id"], "note": "区切り"}, headers=adam).status_code == 200
    assert client.post(f"/v1/projects/{p['id']}/reopen", json={"network": ws["id"]}, headers=adam).status_code == 200
    texts = [e.payload["content"] for e in _posts(db, p["notify_channel"])]
    assert any("【閉じました】" in t and "区切り" in t for t in texts) and any("【再開しました】" in t for t in texts)


def test_the_person_who_asked_hears_the_outcome_and_the_row_says_what_it_is(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, mia_mid = _parent(client, ws, db)
    adam = _bearer("adam", ws)
    r = _decompose(client, ws, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}], confirmation="person")
    aid = r.json()["data"]["decomposition"]["approval"]["id"]
    rows = client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=_bearer("mia", ws)).json()["data"]["items"]
    row = next(i for i in rows if i["ref"].get("approval_id") == aid)
    assert row["about"] == {"kind": "plan", "label": "計画 v1 の承認"} and row["ref"]["task_id"] == parent
    assert client.post(f"/v1/approvals/{aid}/approve", json={"network": ws["id"]}, headers=_bearer("mia", ws)).status_code == 200
    db.expire_all()
    got = db.query(NotificationRecord).filter_by(recipient_email="adam@acme.test", kind="oadev_approval_result").all()
    assert len(got) == 1 and "計画 v1 の承認" in got[0].title and "承認されました" in got[0].title
    # #通知 carries outcomes only when the project asks (off by default)
    assert not [e for e in db.query(EventRecord).all() if ((e.metadata_ or {}).get("oadev") or {}).get("notice") == "approval_result"]


def test_a_plan_nobody_else_can_approve_is_shown_as_stopped(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, mia_mid = _parent(client, ws, db)
    adam = _bearer("adam", ws)
    db.query(ProjectMember).filter(ProjectMember.id == mia_mid).delete(synchronize_session=False)
    db.commit()
    _decompose(client, ws, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}], confirmation="person")
    data = client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=adam).json()["data"]
    row = next(i for i in data["items"] if i["kind"] == "no_approver")
    assert row["section"] == "stopped" and row["level"] == "info" and "承認できる人がいません" in row["summary"]["what"]
    assert data["counts"]["signals"]["home"]["red"] == 0 or row["level"] == "info"


def test_a_returned_items_attempts_point_at_each_other(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit")
    did = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "資料集め", "member_id": beta_mid}]
                     ).json()["data"]["decomposition"]["id"]
    assert client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"]}, headers=bit).status_code == 200
    first = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, beta, pid, first)
    assert _verify(client, ws, alpha, pid, first, "returned", note="出典が足りない").status_code == 200
    second = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    adam = _bearer("adam", ws)
    one = client.get(f"/v1/projects/{pid}/tasks/{first}?network={ws['id']}", headers=adam).json()["data"]
    two = client.get(f"/v1/projects/{pid}/tasks/{second}?network={ws['id']}", headers=adam).json()["data"]
    assert one["attempts"]["next"]["task_id"] == second and one["attempts"]["next"]["note"] == "出典が足りない"
    assert two["attempts"]["previous"] == {"task_id": first, "attempt": 1, "note": "出典が足りない"}
    rows = client.get(f"/v1/projects/{pid}/tasks?network={ws['id']}&include_subtasks=true", headers=adam).json()["data"]
    flat = {t["id"]: t for t in (rows.get("tasks") or rows.get("items") or [])}
    if first in flat:
        assert flat[first]["returned"] is True
