# -*- coding: utf-8 -*-
"""OAdev fork — notify redesign N2 (2026-11-30): the notices people should get, and wording for people.

Usability test 2 found these missing: a finished task never reached the person who asked for it; a closed project
never reached its members; nobody heard they had been added or made a role's representative. Each is now a blue
notice in the inbox. A person's request no longer carries the agents' expected-flow text, and a returned item's
next attempt says so in its title."""
from app.models import EventRecord

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task, _tact


def _notices(client, ws, who, notice=None):
    r = client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    rows = [i for i in r.json()["data"]["items"] if i["kind"] == "notice"]
    return [i for i in rows if not notice or i["notice"] == notice]


def test_a_finished_task_reaches_the_person_who_asked(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    tid = _task(client, ws, adam, pid, alpha_mid, title="調べもの").json()["data"]["task"]["id"]
    for a in ("accept", "start", "complete"):
        assert _tact(client, ws, _agent(ws), pid, tid, a).status_code == 200
    rows = _notices(client, ws, "adam", "oadev_task_done")
    assert len(rows) == 1 and "調べもの" in rows[0]["summary"]["what"] and "終わりました" in rows[0]["summary"]["what"]
    assert rows[0]["level"] == "info" and rows[0]["section"] == "info" and rows[0]["ref"]["task_id"] == tid
    s = client.get("/v1/oadev/signals", params={"network": ws["id"]}, headers=adam).json()["data"]
    assert s["projects"][pid]["blue"] is True
    # one's own task: no notice to oneself
    own = _task(client, ws, _bearer("mia", ws), pid, mia_mid, title="自分の").json()["data"]["task"]["id"]
    for a in ("accept", "start", "complete"):
        _tact(client, ws, _bearer("mia", ws), pid, own, a)
    assert not _notices(client, ws, "mia", "oadev_task_done")


def test_closing_and_reopening_reach_the_members_not_the_closer(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    assert client.post(f"/v1/projects/{pid}/close", json={"network": ws["id"], "note": "目的を達した"},
                       headers=adam).status_code == 200
    rows = _notices(client, ws, "mia", "oadev_project_closed")
    assert len(rows) == 1 and "閉じられました" in rows[0]["summary"]["what"] and "目的を達した" in rows[0]["summary"]["excerpt"]
    assert not _notices(client, ws, "adam", "oadev_project_closed")
    assert client.post(f"/v1/projects/{pid}/reopen", json={"network": ws["id"]}, headers=adam).status_code == 200
    assert any("再開されました" in r["summary"]["what"] for r in _notices(client, ws, "mia", "oadev_project_closed"))


def test_added_and_made_a_representative_are_told(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)          # _setup adds mia
    assert len(_notices(client, ws, "mia", "oadev_member_added")) == 1
    adam = _bearer("adam", ws)
    r = client.post(f"/v1/projects/{pid}/org/units", json={"network": ws["id"], "name": "レビュー", "member_id": mia_mid},
                    headers=adam)
    assert r.status_code == 200, r.text
    rows = _notices(client, ws, "mia", "oadev_role_assigned")
    assert len(rows) == 1 and "レビュー" in rows[0]["summary"]["what"]


def test_a_persons_request_has_no_agent_flow_text(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    _task(client, ws, _bearer("adam", ws), pid, mia_mid, title="人への依頼")
    _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="エージェントへの依頼")
    db.expire_all()
    texts = [(e.payload or {}).get("content") or "" for e in db.query(EventRecord).all()]
    to_mia = [t for t in texts if "人への依頼" in t]               # N3: a person's record post mentions nobody
    to_alpha = [t for t in texts if "エージェントへの依頼" in t and "@agent-alpha" in t]
    assert to_mia and all("期待する流れ" not in t and "deliverable" not in t and "@" not in t for t in to_mia)
    assert to_alpha and any("期待する流れ" in t for t in to_alpha)


def test_a_returned_items_next_attempt_says_so_in_its_title(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit")
    did = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "資料集め", "member_id": beta_mid}]
                     ).json()["data"]["decomposition"]["id"]
    assert client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"]}, headers=bit).status_code == 200
    first = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, beta, pid, first)
    assert _verify(client, ws, alpha, pid, first, "returned", note="出典が足りない").status_code == 200
    again = _item(_plan(client, ws, pid, parent), "a")
    assert again["attempt"] == 2 and again["task"]["title"] == "資料集め（2 回目・差し戻し）"


def test_a_team_mention_says_which_role_called_you(client, workspace, db, people):
    """Theme 9: @<role> reaches the representative; their inbox row says they were called as that role."""
    from types import SimpleNamespace
    from app.oadev import inbox
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    u = client.post(f"/v1/projects/{pid}/org/units", json={"network": ws["id"], "name": "設計", "member_id": mia_mid},
                    headers=_bearer("adam", ws)).json()["data"]
    handle = next(x["handle"] for x in u["units"] if x["name"] == "設計")
    n = SimpleNamespace(title="Adam mentioned you in 全体", created_by="human:adam@acme.test")
    role = inbox._role_called(db, ws["id"], pid, "mia@acme.test", f"@{handle} 見てください", {})
    assert role == "設計"
    assert inbox._mention_title(n, "general", role) == "Adam が「設計」の代表としてあなたを呼びました（general）"
    assert inbox._role_called(db, ws["id"], pid, "adam@acme.test", f"@{handle} 見てください", {}) is None
    assert inbox._mention_title(n, "general") == "Adam があなたを呼びました（general）"


def test_a_verification_row_says_anyone_of_them_will_do(client, workspace, db, people):
    """Theme 18: the parent's assignee or an owner may verify; the row says one of them is enough."""
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, beta, bit = _agent(ws), _agent(ws, "agent-beta"), _agent(ws, "bit")
    did = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "下調べ", "member_id": beta_mid}]
                     ).json()["data"]["decomposition"]["id"]
    assert client.post(f"/v1/oadev/decompositions/{did}/confirm", json={"network": ws["id"]}, headers=bit).status_code == 200
    _finish(client, ws, beta, pid, _item(_plan(client, ws, pid, parent), "a")["task"]["id"])
    r = client.get("/v1/oadev/inbox", params={"network": ws["id"]}, headers=_bearer("adam", ws)).json()["data"]["items"]
    rows = [i for i in r if i["kind"] == "verification"]
    assert rows and all(i.get("shared") is True for i in rows)


def test_a_plan_nobody_else_can_approve_says_so(client, workspace, db, people):
    """§6.3: when the proposer is the only person in the project, the reason tells them what to do."""
    from app.oadev.models import ProjectMember
    ws = workspace
    pid, parent, alpha_mid, beta_mid, mia_mid = _parent(client, ws, db)
    adam = _bearer("adam", ws)
    db.query(ProjectMember).filter(ProjectMember.id == mia_mid).delete(synchronize_session=False)
    db.commit()
    r = _decompose(client, ws, adam, pid, parent, [{"key": "a", "title": "A", "member_id": beta_mid}], confirmation="person")
    assert r.status_code == 200, r.text
    d = client.get(f"/v1/projects/{pid}/tasks/{parent}?network={ws['id']}", headers=adam).json()["data"]
    assert {"name": "approve_plan", "reason_code": "self_plan_alone"} in d["blocked"]
