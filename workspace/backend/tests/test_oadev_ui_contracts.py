# -*- coding: utf-8 -*-
"""OAdev fork — prototype 13 (U0a): threads (visibility follows the parent), categories
and the sidebar, task channels with idempotency, oadev.changed after commit, and the
single-task read whose actions / blocked match what the routes really accept."""

import json

from sqlalchemy import delete, func, select

from app.models import Channel, ChannelHumanMember, ChannelMember, EventRecord
from app.oadev.models import OadevThreadLink, ProjectTask

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_audit import UI_EXPECTED
from tests.test_oadev_reminders import BRIEF, _setup
from tests.test_oadev_tasks import _task, _tact


def _post(client, ws, channel=BRIEF, text="スレッドの起点"):
    r = client.post("/v1/events", json={"type": "workspace.message.posted", "source": "human:adam",
                    "target": f"channel/{channel}", "network": ws["id"],
                    "payload": {"content": text, "message_type": "chat"}}, headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


def _channel(db, name=BRIEF):
    db.expire_all()
    return db.execute(select(Channel).where(Channel.name == name)).scalar_one()


def _thread(client, ws, headers, parent_id, root, **extra):
    return client.post(f"/v1/oadev/channels/{parent_id}/threads", json={"network": ws["id"], "root_event_id": root, **extra},
                       headers=headers)


def _hidden_for(db, ws, who):
    from app.services.access_model import hidden_channel_names, resolve_principal
    db.expire_all()
    return hidden_channel_names(db, ws["id"], resolve_principal(db, ws["id"], None, f"Bearer {who}"))


class TestThreads:
    def test_create_is_idempotent_and_checked(self, client, workspace, db, people):
        ws = workspace
        pid, alpha_mid, _ = _setup(client, ws)
        parent = _channel(db)
        db.add(ChannelMember(channel_id=parent.id, agent_name="agent-alpha"))
        db.commit()
        root = _post(client, ws)
        r = _thread(client, ws, _bearer("adam", ws), parent.id, root)
        assert r.status_code == 200 and r.json()["data"]["created"] is True
        th = r.json()["data"]["thread"]
        assert th["title"] == "スレッドの起点" and th["parent_channel_id"] == parent.id and th["message_count"] == 0
        again = _thread(client, ws, _bearer("adam", ws), parent.id, root).json()["data"]
        assert again["created"] is False and again["thread"]["id"] == th["id"]
        assert db.execute(select(func.count()).select_from(OadevThreadLink)).scalar_one() == 1
        # agents of the parent are in; no history was copied
        assert db.execute(select(ChannelMember.agent_name).where(ChannelMember.channel_id == th["id"])).scalars().all() == ["agent-alpha"]
        thread_ch = db.get(Channel, th["id"])
        assert db.execute(select(func.count(EventRecord.id)).where(EventRecord.target == f"channel/{thread_ch.name}")).scalar_one() == 0
        # no nesting; the root must be a post of the parent
        _post(client, ws, channel=thread_ch.name, text="中の投稿")
        inner = db.execute(select(EventRecord.id).where(EventRecord.target == f"channel/{thread_ch.name}")).scalar_one()
        assert _thread(client, ws, _bearer("adam", ws), thread_ch.id, inner).status_code == 400
        assert _thread(client, ws, _bearer("adam", ws), parent.id, inner).status_code == 400
        assert _thread(client, ws, _bearer("vic", ws), parent.id, _post(client, ws)).status_code == 403   # viewer
        listed = client.get(f"/v1/oadev/channels/{parent.id}/threads?network={ws['id']}&active=true",
                            headers=_bearer("mia", ws)).json()["data"]["threads"]
        assert [t["id"] for t in listed] == [th["id"]] and listed[0]["message_count"] == 1

    def test_visibility_follows_the_parent(self, client, workspace, db, people):
        ws = workspace
        _setup(client, ws)
        parent = _channel(db)
        parent.visibility, parent.owner_email = "private", "adam@acme.test"
        db.add(ChannelHumanMember(channel_id=parent.id, user_email="mia@acme.test"))
        db.commit()
        th = _thread(client, ws, _bearer("adam", ws), parent.id, _post(client, ws)).json()["data"]["thread"]
        assert th["name"] not in _hidden_for(db, ws, "mia")
        assert {parent.name, th["name"]} <= _hidden_for(db, ws, "vic")
        url = f"/v1/oadev/channels/{parent.id}/threads?network={ws['id']}"
        assert client.get(url, headers=_bearer("mia", ws)).status_code == 200
        # take mia out of the parent: the thread (where she is still a member row) goes dark too
        db.execute(delete(ChannelHumanMember).where(ChannelHumanMember.channel_id == parent.id,
                                                    ChannelHumanMember.user_email == "mia@acme.test"))
        db.commit()
        assert th["name"] in _hidden_for(db, ws, "mia")
        assert client.get(url, headers=_bearer("mia", ws)).status_code == 404
        from app.services.access_model import can_view_channel, resolve_principal
        assert can_view_channel(db, ws["id"], resolve_principal(db, ws["id"], None, "Bearer mia"), db.get(Channel, th["id"])) is False
        # and back in: visible again
        db.add(ChannelHumanMember(channel_id=parent.id, user_email="mia@acme.test"))
        db.commit()
        assert th["name"] not in _hidden_for(db, ws, "mia")


class TestCategories:
    def test_layout_rights_and_two_projects(self, client, workspace, db, people):
        ws = workspace
        pid, _, _ = _setup(client, ws)
        adam = _bearer("adam", ws)
        base = f"/v1/projects/{pid}/categories"
        assert client.post(base, json={"network": ws["id"], "name": "運営"}, headers=_bearer("mia", ws)).status_code == 403
        ops = client.post(base, json={"network": ws["id"], "name": "運営"}, headers=adam).json()["data"]["category"]
        dev = client.post(base, json={"network": ws["id"], "name": "開発"}, headers=adam).json()["data"]["category"]
        assert client.post(base, json={"network": ws["id"], "name": "運営"}, headers=adam).status_code == 409
        ch = _channel(db)
        r = client.put(f"/v1/projects/{pid}/channels/{ch.id}/category", json={"network": ws["id"], "category_id": dev["id"]},
                       headers=adam)
        assert r.status_code == 200
        side = client.get(f"/v1/projects/{pid}/sidebar?network={ws['id']}", headers=_bearer("mia", ws)).json()["data"]
        assert [(c["name"], [x["id"] for x in c["channels"]]) for c in side["categories"]] == [("運営", []), ("開発", [ch.id])]
        assert side["uncategorized"] == [] and side["fixed"]["members"] >= 2
        # the whole order in one call; every category exactly once
        order = f"{base}/order"
        assert client.put(order, json={"network": ws["id"], "categories": [{"id": dev["id"]}]}, headers=adam).status_code == 400
        r = client.put(order, json={"network": ws["id"], "categories": [{"id": dev["id"], "channels": [ch.id]},
                                                                          {"id": ops["id"], "channels": []}]}, headers=adam)
        assert [c["name"] for c in r.json()["data"]["categories"]] == ["開発", "運営"]
        # rename, then delete: the channel goes back to uncategorized
        assert client.patch(f"{base}/{dev['id']}", json={"network": ws["id"], "name": "実装"}, headers=adam).status_code == 200
        d = client.delete(f"{base}/{dev['id']}?network={ws['id']}", headers=adam).json()["data"]
        assert d["channels_uncategorized"] == 1
        side = client.get(f"/v1/projects/{pid}/sidebar?network={ws['id']}", headers=adam).json()["data"]
        assert [c["id"] for c in side["uncategorized"]] == [ch.id] and side["uncategorized"][0]["brief"] is True
        # the same channel in a second project, in a category of that project
        p2 = client.post("/v1/projects", json={"network": ws["id"], "name": "二つ目"}, headers=adam).json()["data"]["id"]
        assert client.post(f"/v1/projects/{p2}/channels", json={"network": ws["id"], "channel": BRIEF}, headers=_tok(ws)).status_code == 200
        c2 = client.post(f"/v1/projects/{p2}/categories", json={"network": ws["id"], "name": "共有"}, headers=adam).json()["data"]["category"]
        assert client.put(f"/v1/projects/{p2}/channels/{ch.id}/category", json={"network": ws["id"], "category_id": c2["id"]},
                          headers=adam).status_code == 200
        assert client.put(f"/v1/projects/{pid}/channels/{ch.id}/category", json={"network": ws["id"], "category_id": ops["id"]},
                          headers=adam).status_code == 200
        s1 = client.get(f"/v1/projects/{pid}/sidebar?network={ws['id']}", headers=adam).json()["data"]
        s2 = client.get(f"/v1/projects/{p2}/sidebar?network={ws['id']}", headers=adam).json()["data"]
        assert s1["categories"][0]["channels"][0]["id"] == ch.id and s2["categories"][0]["name"] == "共有"
        assert client.put(f"/v1/projects/{pid}/channels/{ch.id}/category", json={"network": ws["id"], "category_id": c2["id"]},
                          headers=adam).status_code == 400   # another project's category

    def test_sidebar_hangs_threads_under_their_channel(self, client, workspace, db, people):
        ws = workspace
        pid, _, _ = _setup(client, ws)
        parent = _channel(db)
        th = _thread(client, ws, _bearer("adam", ws), parent.id, _post(client, ws)).json()["data"]["thread"]
        side = client.get(f"/v1/projects/{pid}/sidebar?network={ws['id']}", headers=_bearer("adam", ws)).json()["data"]
        ch = side["uncategorized"][0]
        assert ch["id"] == parent.id and [t["id"] for t in ch["threads"]] == [th["id"]]


class TestTaskChannels:
    def test_own_channel_idempotency_and_archive(self, client, workspace, db, people):
        ws = workspace
        pid, alpha_mid, _ = _setup(client, ws)
        adam, alpha = _bearer("adam", ws), _agent(ws)
        body = dict(title="画面の骨組み", create_channel=True, client_request_id="req-1")
        r = _task(client, ws, adam, pid, alpha_mid, **body)
        assert r.status_code == 200, r.text
        t = r.json()["data"]["task"]
        again = _task(client, ws, adam, pid, alpha_mid, **body)
        assert again.json()["data"]["task"]["id"] == t["id"] and again.headers.get("X-Idempotent-Replay") == "true"
        assert _task(client, ws, adam, pid, alpha_mid, **{**body, "title": "別物"}).status_code == 409
        assert db.execute(select(func.count(ProjectTask.id))).scalar_one() == 1
        db.expire_all()
        ch = db.get(Channel, db.get(ProjectTask, t["id"]).channel_id)
        assert t["channel"] == ch.name
        assert ch.title == "画面の骨組み" and ch.is_channel is True
        assert db.execute(select(ChannelMember.agent_name).where(ChannelMember.channel_id == ch.id)).scalars().all() == ["agent-alpha"]
        side = client.get(f"/v1/projects/{pid}/sidebar?network={ws['id']}", headers=adam).json()["data"]
        assert [(c["name"], [x["id"] for x in c["channels"]]) for c in side["categories"]] == [("タスク", [ch.id])]
        assert _task(client, ws, adam, pid, alpha_mid, title="x", create_channel=True, channel=BRIEF).status_code == 400
        # the title follows; done archives, reopen restores
        client.patch(f"/v1/projects/{pid}/tasks/{t['id']}", json={"network": ws["id"], "title": "画面の骨組み v2"}, headers=adam)
        db.expire_all()
        assert db.get(Channel, ch.id).title == "画面の骨組み v2"
        for a in ("accept", "start", "complete"):
            assert _tact(client, ws, alpha, pid, t["id"], a).status_code == 200
        db.expire_all()
        assert db.get(Channel, ch.id).status == "archived"
        assert _tact(client, ws, adam, pid, t["id"], "reopen").status_code == 200
        db.expire_all()
        assert db.get(Channel, ch.id).status == "active"
        detail = client.get(f"/v1/projects/{pid}/tasks/{t['id']}?network={ws['id']}", headers=adam).json()["data"]
        assert detail["channel"] == {"id": ch.id, "own": True, "status": "active"}


class TestChanges:
    def test_published_after_commit_only_and_never_stored(self, client, workspace, db, people, monkeypatch):
        ws = workspace
        sent = []
        from app import cache
        monkeypatch.setattr(cache, "publish_event", lambda channel, data: sent.append((channel, json.loads(data))))
        pid, alpha_mid, _ = _setup(client, ws)
        sent.clear()
        t = _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="変更を流す").json()["data"]["task"]
        mine = [e for ch, e in sent if e.get("type") == "oadev.changed" and e["target_id"] == t["id"]]
        assert mine and mine[0]["kind"] == "task" and mine[0]["project_id"] == pid and mine[0]["visibility"] == "workspace"
        assert all(ch == f"ws:{ws['id']}:events" for ch, e in sent if e.get("type") == "oadev.changed")
        assert db.execute(select(func.count(EventRecord.id)).where(EventRecord.type == "oadev.changed")).scalar_one() == 0
        # a rolled back write publishes nothing
        from app.oadev import audit
        sent.clear()
        audit.record(db, None, "test.rollback", "task", "gone", workspace_id=ws["id"], actor=("system", "t", "system:t"))
        db.rollback()
        audit.record(db, None, "test.commit", "task", "kept", workspace_id=ws["id"], actor=("system", "t", "system:t"))
        db.commit()
        ids = [e["target_id"] for _, e in sent if e.get("type") == "oadev.changed"]
        assert ids == ["kept"]
        # the polling twin
        r = client.get(f"/v1/oadev/changes?network={ws['id']}", headers=_bearer("mia", ws)).json()["data"]
        assert any(c["target_id"] == t["id"] and c["action"] == "task.create" for c in r["changes"])
        later = client.get("/v1/oadev/changes", params={"network": ws["id"], "since": r["cursor"]}, headers=_bearer("mia", ws)).json()["data"]
        assert later["changes"] == []


TRANSITIONS = ("accept", "decline", "start", "complete", "reopen", "rerequest")


def _in_state(client, ws, pid, alpha_mid, state):
    adam, alpha = _bearer("adam", ws), _agent(ws)
    t = _task(client, ws, adam, pid, alpha_mid, title=f"{state} の確認").json()["data"]["task"]["id"]
    path = {"requested": [], "accepted": ["accept"], "in_progress": ["accept", "start"],
            "done": ["accept", "start", "complete"], "declined": ["decline"]}[state]
    for a in path:
        assert _tact(client, ws, alpha, pid, t, a, reason="理由").status_code == 200
    return t


def _detail(client, ws, headers, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}?network={ws['id']}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


class TestActions:
    def test_listed_means_200_for_every_state_and_caller(self, client, workspace, db, people):
        ws = workspace
        _join(client, ws, "bit")
        _join(client, ws, "agent-beta")
        pid, alpha_mid, _ = _setup(client, ws)
        _add_member(client, ws, pid, "agent", "agent-beta")
        callers = {"adam": _bearer("adam", ws), "alpha": _agent(ws), "beta": _agent(ws, "agent-beta"),
                   "bit": _agent(ws, "bit")}
        for state in ("requested", "accepted", "in_progress", "done", "declined"):
            for who, h in callers.items():
                for action in TRANSITIONS:
                    tid = _in_state(client, ws, pid, alpha_mid, state)
                    d = _detail(client, ws, h, pid, tid)
                    listed = {a["name"] for a in d["actions"]}
                    code = _tact(client, ws, h, pid, tid, action, reason="理由").status_code
                    assert (code == 200) == (action in listed), (state, who, action, code, sorted(listed))
                    if code != 200 and action in {b["name"] for b in d["blocked"]}:
                        assert code in (403, 409)
            d = _detail(client, ws, callers["adam"], pid, _in_state(client, ws, pid, alpha_mid, state))
            if state == "requested":
                assert d["next"]["actor"] == "agent-alpha" and d["next"]["action"] == "accept"
                assert {"name": "accept", "reason_code": "not_assignee"} in d["blocked"]
            if state == "done":
                assert d["next"] is None

    def test_decomposition_reasons_match_the_routes(self, client, workspace, db, people):
        ws = workspace
        _join(client, ws, "bit")
        pid, alpha_mid, _ = _setup(client, ws)
        alpha, bit = _agent(ws), _agent(ws, "bit")
        parent = _task(client, ws, bit, pid, alpha_mid, title="親").json()["data"]["task"]["id"]
        for a in ("accept", "start"):
            _tact(client, ws, alpha, pid, parent, a)
        assert "decompose" in {a["name"] for a in _detail(client, ws, alpha, pid, parent)["actions"]}
        r = client.post(f"/v1/projects/{pid}/tasks/{parent}/decompose", json={"network": ws["id"], "items": [
            {"key": "a", "title": "子", "member_id": alpha_mid}]}, headers=alpha)
        assert r.status_code == 200, r.text
        d = _detail(client, ws, alpha, pid, parent)
        assert {"name": "complete", "reason_code": "children_unsettled"} in d["blocked"]
        assert _tact(client, ws, alpha, pid, parent, "complete").status_code == 409
        assert d["next"]["actor"] == "sub_tasks" and d["children"]["count"] == 1
        child = d["children"]["items"][0]["task_id"]
        for a in ("accept", "start", "complete"):
            _tact(client, ws, alpha, pid, child, a)
        cd = _detail(client, ws, alpha, pid, child)
        assert {"name": "verify", "reason_code": "self_verification"} in cd["blocked"]
        assert cd["parent"]["id"] == parent and cd["item"]["status"] == "submitted"
        assert client.post(f"/v1/projects/{pid}/tasks/{child}/verify", json={"network": ws["id"], "result": "accepted"},
                           headers=alpha).status_code == 403
        assert "verify" in {a["name"] for a in _detail(client, ws, bit, pid, child)["actions"]}
        assert client.post(f"/v1/projects/{pid}/tasks/{child}/verify", json={"network": ws["id"], "result": "accepted"},
                           headers=bit).status_code == 200
        d = _detail(client, ws, alpha, pid, parent)
        assert "complete" in {a["name"] for a in d["actions"]} and d["next"]["action"] == "complete"
        assert _tact(client, ws, alpha, pid, parent, "complete").status_code == 200


def test_every_ui_route_writes_audit(client, workspace, db, people):
    from tests.test_oadev_templates_envs import _actions
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    parent = _channel(db)
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert UI_EXPECTED[key] in _actions(db)[check.seen:], key
        check.seen = len(_actions(db))
        hit.add(key)
        return resp.json()["data"]
    root = _post(client, ws)
    check.seen = len(_actions(db))
    check(("POST", "/v1/oadev/channels/{channel_id}/threads"), _thread(client, ws, adam, parent.id, root))
    c = check(("POST", "/v1/projects/{project_id}/categories"),
              client.post(f"/v1/projects/{pid}/categories", json={"network": ws["id"], "name": "A"}, headers=adam))["category"]
    check(("PATCH", "/v1/projects/{project_id}/categories/{cid}"),
          client.patch(f"/v1/projects/{pid}/categories/{c['id']}", json={"network": ws["id"], "name": "B"}, headers=adam))
    check(("PUT", "/v1/projects/{project_id}/channels/{channel_id}/category"),
          client.put(f"/v1/projects/{pid}/channels/{parent.id}/category", json={"network": ws["id"], "category_id": c["id"]},
                     headers=adam))
    check(("PUT", "/v1/projects/{project_id}/categories/order"),
          client.put(f"/v1/projects/{pid}/categories/order", json={"network": ws["id"], "categories": [
              {"id": c["id"], "channels": [parent.id]}]}, headers=adam))
    made = check(("POST", "/v1/projects/{project_id}/channels/new"),
                 client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": "設計の相談", "category_id": c["id"]},
                             headers=adam))["channel"]
    side = client.get(f"/v1/projects/{pid}/sidebar", params={"network": ws["id"]}, headers=adam).json()["data"]
    assert any(ch["id"] == made["id"] and ch["title"] == "設計の相談" for cat in side["categories"] if cat["id"] == c["id"] for ch in cat["channels"])
    assert client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": "x"},
                       headers=_bearer("mia", ws)).status_code == 403          # edit right, like categories
    assert client.post(f"/v1/projects/{pid}/channels/new", json={"network": ws["id"], "title": " "}, headers=adam).status_code == 400
    check(("DELETE", "/v1/projects/{project_id}/categories/{cid}"),
          client.delete(f"/v1/projects/{pid}/categories/{c['id']}?network={ws['id']}", headers=adam))
    check(("POST", "/v1/projects/{project_id}/close"),       # U9 A-1
          client.post(f"/v1/projects/{pid}/close", json={"network": ws["id"]}, headers=adam))
    check(("POST", "/v1/projects/{project_id}/reopen"),
          client.post(f"/v1/projects/{pid}/reopen", json={"network": ws["id"]}, headers=adam))
    assert hit == set(UI_EXPECTED)


class TestNotifyChannel:
    """Prototype 13 §11 (Kie: (a)): notifications go task channel → #通知 → brief.
    N3 (N-a / N-b): agents' instructions go to the 作業連絡 channel instead; #通知 carries what people must act on."""

    def _posted(self, db, channel_name):
        db.expire_all()
        return db.execute(select(func.count(EventRecord.id)).where(
            EventRecord.target == f"channel/{channel_name}", EventRecord.source == "system:projects")).scalar_one()

    def test_new_project_gets_both_and_notices_go_to_notify(self, client, workspace, db, people):
        ws = workspace
        adam = _bearer("adam", ws)
        p = client.post("/v1/projects", json={"network": ws["id"], "name": "通知を分ける", "create_channels": True},
                        headers=adam).json()["data"]
        assert p["brief_channel"] and p["notify_channel"] and p["brief_channel"] != p["notify_channel"]
        assert {db.execute(select(Channel.title).where(Channel.name == n)).scalar_one()
                for n in (p["brief_channel"], p["notify_channel"])} == {"全体", "通知"}
        _join(client, ws, "agent-alpha")
        mid = _add_member(client, ws, p["id"], "agent", "agent-alpha")
        assert _task(client, ws, adam, p["id"], mid, title="通知の行き先").status_code == 200
        from app.oadev.models import Project as _P
        db.expire_all()
        work = db.get(Channel, db.get(_P, p["id"]).work_channel_id)
        assert self._posted(db, work.name) == 1                     # the agent's instruction: 作業連絡
        assert self._posted(db, p["notify_channel"]) == 0 and self._posted(db, p["brief_channel"]) == 0
        mia = _add_member(client, ws, p["id"], "human", "mia@acme.test")
        assert _task(client, ws, adam, p["id"], mia, title="人への依頼").status_code == 200
        assert self._posted(db, p["notify_channel"]) == 1           # needs-action for a person: #通知
        side = client.get(f"/v1/projects/{p['id']}/sidebar?network={ws['id']}", headers=adam).json()["data"]
        assert [(c["brief"], c["notify"]) for c in side["uncategorized"]] == [(True, False), (False, True)]
        assert [c["work"] for c in side["system"]] == [True]        # 作業連絡: its own folded group
        # a task with its own channel still wins
        r = _task(client, ws, adam, p["id"], mid, title="専用", create_channel=True)
        own = db.get(Channel, db.get(ProjectTask, r.json()["data"]["task"]["id"]).channel_id)
        assert self._posted(db, own.name) == 1 and self._posted(db, work.name) == 1

    def test_existing_projects_keep_the_brief_until_set(self, client, workspace, db, people):
        ws = workspace
        pid, alpha_mid, _ = _setup(client, ws)
        adam = _bearer("adam", ws)
        mia = [m["id"] for m in client.get(f"/v1/projects/{pid}?network={ws['id']}", headers=adam).json()["data"]["members"]
               if m["ref"] == "mia@acme.test"][0]
        _task(client, ws, adam, pid, mia, title="従来どおり")          # N3: a person's request (agents → 作業連絡)
        assert self._posted(db, BRIEF) == 1
        from tests.test_oadev_reminders import _fresh_channel
        _fresh_channel(client, ws, "proj-notify")
        url = f"/v1/projects/{pid}"
        assert client.patch(url, json={"network": ws["id"], "notify_channel": "proj-notify"}, headers=adam).status_code == 400
        client.post(f"{url}/channels", json={"network": ws["id"], "channel": "proj-notify"}, headers=_tok(ws))
        assert client.patch(url, json={"network": ws["id"], "notify_channel": "proj-notify"}, headers=_bearer("mia", ws)).status_code == 403
        r = client.patch(url, json={"network": ws["id"], "notify_channel": "proj-notify"}, headers=adam)
        assert r.status_code == 200 and r.json()["data"]["notify_channel"] == "proj-notify"
        _task(client, ws, adam, pid, mia, title="通知先へ")
        assert self._posted(db, "proj-notify") == 1 and self._posted(db, BRIEF) == 1
        # unlinking the channel puts notices back on the brief
        client.delete(f"{url}/channels/proj-notify?network={ws['id']}", headers=adam)
        assert client.get(f"{url}?network={ws['id']}", headers=adam).json()["data"]["notify_channel"] is None
        _task(client, ws, adam, pid, mia, title="また brief へ")
        assert self._posted(db, BRIEF) == 2
