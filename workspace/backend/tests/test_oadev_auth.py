# -*- coding: utf-8 -*-
"""OAdev fork — prototype 12: machine principals at the edge (scopes, agent
names, rotate / revoke, the shared token after migration), the login
allow-list, the verified sender (observe / enforce) and the collaborator
fallback switch."""

from sqlalchemy import select

from app.models import EventRecord as EventRow, User, WorkspaceCollaborator
from app.oadev.models import AuditLog

from tests.test_visibility import _bearer, _claims, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_audit import PRINCIPAL_EXPECTED
from tests.test_oadev_reminders import BRIEF, _setup


def _issue(client, ws, headers, name, **extra):
    return client.post("/v1/oadev/principals", json={"network": ws["id"], "name": name, **extra}, headers=headers)


def _p(ws, token, agent=None):
    h = {"X-Workspace-Token": token}
    if agent:
        h["X-Agent-Name"] = agent
    return h


def _usage(client, ws, headers):
    return client.post("/v1/oadev/usage", headers=headers, json={
        "network": ws["id"], "source": "claude-code", "reporter": "usage-collector", "records": [
            {"external_id": "x1", "agent_name": "agent-alpha", "occurred_at": "2026-11-26T01:00:00Z",
             "input_tokens": 1, "output_tokens": 1}]})


def _say(client, ws, headers, *, sender_email=None, channel=BRIEF, by="someone"):
    payload = {"content": "hello", "message_type": "chat"}
    if sender_email:
        payload["sender_email"] = sender_email
    r = client.post("/v1/events", json={"type": "workspace.message.posted", "source": f"human:{by}",
                                        "target": f"channel/{channel}", "network": ws["id"], "payload": payload},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


def _row(db, eid):
    db.expire_all()
    return db.get(EventRow, eid)


class TestPrincipals:
    def test_only_admins_issue_and_the_token_is_shown_once(self, client, workspace, db, people):
        ws = workspace
        _join(client, ws, "bit")
        adam = _bearer("adam", ws)
        assert _issue(client, ws, _bearer("mia", ws), "collector").status_code == 403
        assert _issue(client, ws, _agent(ws, "bit"), "collector").status_code == 403    # bit cannot widen itself
        assert _issue(client, ws, _tok(ws), "collector").status_code == 403
        r = _issue(client, ws, adam, "collector")
        assert r.status_code == 200 and r.json()["data"]["token"].startswith("oap_")
        assert r.json()["data"]["principal"]["scopes"] == ["POST /v1/oadev/usage"]
        assert _issue(client, ws, adam, "collector").status_code == 409
        assert _issue(client, ws, adam, "custom").status_code == 400                       # no preset → scopes needed
        assert _issue(client, ws, adam, "custom", scopes=["GET /v1/projects"]).status_code == 200
        assert _issue(client, ws, adam, "custom2", scopes=["rm -rf /"]).status_code == 400
        listing = client.get(f"/v1/oadev/principals?network={ws['id']}", headers=_agent(ws, "bit")).json()["data"]
        assert {p["name"] for p in listing["principals"]} == {"collector", "custom"}
        assert "token" not in str(listing["principals"]) or all("token_hash" not in p for p in listing["principals"])
        assert all("token_hash" not in p and "token" not in p for p in listing["principals"])

    def test_scopes_and_agent_names(self, client, workspace, db, people):
        ws = workspace
        _join(client, ws, "bit")
        pid, _, _ = _setup(client, ws)
        adam = _bearer("adam", ws)
        tok = {n: _issue(client, ws, adam, n).json()["data"]["token"] for n in ("bit-ops", "collector", "reminders", "skills-push")}
        # collector: usage only, no agent name
        assert _usage(client, ws, _p(ws, tok["collector"])).status_code == 200
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_p(ws, tok["collector"])).status_code == 403
        assert _usage(client, ws, _p(ws, tok["collector"], "bit")).status_code == 403
        # reminders: the runner only
        assert client.post("/v1/oadev/reminders/run", json={"network": ws["id"]}, headers=_p(ws, tok["reminders"])).status_code == 200
        assert client.post("/v1/oadev/reminders/run", json={"network": ws["id"]},
                           headers=_p(ws, tok["collector"])).status_code == 403
        # skills-push: sync only, as bit (an empty manifest is the handler's 400, so the edge let it through)
        assert client.post("/v1/oadev/skills/sync", json={"network": ws["id"], "skills": []},
                           headers=_p(ws, tok["skills-push"], "bit")).status_code == 400
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_p(ws, tok["skills-push"], "bit")).status_code == 403
        # bit-ops: bit's owner actions, nobody else's name, never principal management or rotate-token
        r = client.post("/v1/projects", json={"network": ws["id"], "name": "via bit-ops"}, headers=_p(ws, tok["bit-ops"], "bit"))
        assert r.status_code == 200, r.text
        assert client.post("/v1/projects", json={"network": ws["id"], "name": "x"},
                           headers=_p(ws, tok["bit-ops"], "agent-alpha")).status_code == 403
        assert client.get(f"/v1/oadev/principals?network={ws['id']}", headers=_p(ws, tok["bit-ops"], "bit")).status_code == 403
        assert client.post(f"/v1/workspaces/{ws['id']}/rotate-token", json={},
                           headers=_p(ws, tok["bit-ops"], "bit")).status_code == 403
        # the audit row says which credential acted
        db.expire_all()
        row = db.execute(select(AuditLog).where(AuditLog.action == "project.create")
                         .order_by(AuditLog.created_at.desc())).scalars().first()
        assert row.actor_ref == "bit" and "(credential bit-ops)" in row.actor_label

    def test_rotate_revoke_and_unknown_tokens(self, client, workspace, db, people):
        ws = workspace
        adam = _bearer("adam", ws)
        d = _issue(client, ws, adam, "collector").json()["data"]
        old, pid = d["token"], d["principal"]["id"]
        new = client.post(f"/v1/oadev/principals/{pid}/rotate", json={"network": ws["id"]}, headers=adam).json()["data"]["token"]
        assert _usage(client, ws, _p(ws, old)).status_code == 401
        assert _usage(client, ws, _p(ws, new)).status_code == 200
        assert client.delete(f"/v1/oadev/principals/{pid}?network={ws['id']}", headers=adam).status_code == 200
        assert _usage(client, ws, _p(ws, new)).status_code == 401
        assert client.delete(f"/v1/oadev/principals/{pid}?network={ws['id']}", headers=adam).status_code == 409
        assert _usage(client, ws, _p(ws, "oap_" + "x" * 40)).status_code == 401
        again = _issue(client, ws, adam, "collector").json()["data"]       # a revoked name can be issued again
        assert again["principal"]["id"] == pid and _usage(client, ws, _p(ws, again["token"])).status_code == 200

    def test_shared_token_counted_and_required_agents(self, client, workspace, db, people, monkeypatch):
        ws = workspace
        _join(client, ws, "bit")
        _setup(client, ws)
        adam = _bearer("adam", ws)
        bitops = _issue(client, ws, adam, "bit-ops").json()["data"]["token"]
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_agent(ws, "bit")).status_code == 200
        uses = client.get(f"/v1/oadev/principals?network={ws['id']}", headers=adam).json()["data"]["shared_token_uses"]
        assert any(u["agent"] == "bit" and u["count"] >= 1 for u in uses)
        monkeypatch.setenv("OADEV_PRINCIPAL_REQUIRED_AGENTS", "bit")
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_agent(ws, "bit")).status_code == 403
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_p(ws, bitops, "bit")).status_code == 200
        assert client.get(f"/v1/projects?network={ws['id']}", headers=_agent(ws)).status_code == 200   # others unaffected


def test_login_allow_list(client, workspace, db, people, monkeypatch):
    ws = workspace
    url = f"/v1/projects?network={ws['id']}"
    assert client.get(url, headers=_bearer("mia", ws)).status_code == 200
    monkeypatch.setenv("OADEV_ALLOWED_LOGIN_EMAILS", "adam@acme.test, kie@example.test")
    assert client.get(url, headers=_bearer("mia", ws)).status_code == 401
    assert client.get(url, headers=_bearer("adam", ws)).status_code == 200
    assert client.get(url, headers=_tok(ws)).status_code == 200          # machines are not people


class TestVerifiedSender:
    def test_observe_marks_and_overwrites(self, client, workspace, db, people):
        ws = workspace
        _setup(client, ws)
        # a signed-in person claiming another address: the verified one wins
        eid = _say(client, ws, _bearer("mia", ws), sender_email="adam@acme.test")
        row = _row(db, eid)
        mia = db.execute(select(User.id).where(User.email == "mia@acme.test")).scalar_one()
        assert row.payload["sender_email"] == "mia@acme.test"
        assert row.metadata_["oadev_sender"] == {"verified": True, "user_id": mia}
        # token only, an address named: marked, behaviour unchanged (observe)
        eid = _say(client, ws, _tok(ws), sender_email="eve@outside.test")
        row = _row(db, eid)
        assert row.payload["sender_email"] == "eve@outside.test"
        assert row.metadata_["oadev_sender"] == {"verified": False, "claimed": "eve@outside.test", "mode": "observe"}
        assert db.execute(select(WorkspaceCollaborator).where(WorkspaceCollaborator.email == "eve@outside.test")).first()
        # no address at all: nothing to mark
        assert "oadev_sender" not in (_row(db, _say(client, ws, _tok(ws))).metadata_ or {})
        stats = client.get(f"/v1/oadev/sender-checks?network={ws['id']}", headers=_bearer("adam", ws)).json()["data"]
        assert stats["mode"] == "observe" and stats["verified"] >= 1 and stats["unverified"] >= 1
        assert any(u["claimed"] == "eve@outside.test" and u["count"] == 1 for u in stats["unverified_by"])
        assert client.get(f"/v1/oadev/sender-checks?network={ws['id']}", headers=_bearer("mia", ws)).status_code == 403

    def test_enforce_drops_self_declared_addresses(self, client, workspace, db, people, monkeypatch):
        ws = workspace
        _setup(client, ws)
        monkeypatch.setenv("OADEV_VERIFIED_SENDER", "enforce")
        eid = _say(client, ws, _tok(ws), sender_email="eve@outside.test")
        row = _row(db, eid)
        assert "sender_email" not in row.payload and row.metadata_["oadev_sender"]["verified"] is False
        assert db.execute(select(WorkspaceCollaborator).where(WorkspaceCollaborator.email == "eve@outside.test")).first() is None
        # a thread created by a self-declared person is not owned by that address
        r = client.post("/v1/events", json={"type": "network.channel.create", "source": "human:eve", "target": "core",
                        "network": ws["id"], "payload": {"name": "eve-thread", "sender_email": "eve@outside.test",
                                                         "owner_email": "eve@outside.test"}}, headers=_tok(ws))
        assert r.status_code == 200, r.text
        from app.models import Channel
        db.expire_all()
        ch = db.execute(select(Channel).where(Channel.name == "eve-thread")).scalar_one()
        assert (ch.owner_email or "") != "eve@outside.test"
        # a verified person is unaffected
        assert _row(db, _say(client, ws, _bearer("mia", ws))).payload["sender_email"] == "mia@acme.test"


def test_collaborator_fallback_switch(client, workspace, db, people, monkeypatch):
    ws = workspace
    for name in ("zed", "zoe"):
        email = f"{name}@acme.test"
        db.add(WorkspaceCollaborator(workspace_id=ws["id"], email=email, role="editor", added_by=email))
        people[name] = _claims(email, name)
    db.commit()
    url = f"/v1/projects?network={ws['id']}"
    assert client.get(url, headers=_bearer("zed")).status_code == 200            # upstream behaviour by default
    monkeypatch.setenv("OADEV_COLLABORATOR_FALLBACK", "0")
    assert client.get(url, headers=_bearer("zoe")).status_code in (401, 403)     # membership rows only


def test_every_principal_route_writes_audit(client, workspace, db, people):
    from tests.test_oadev_templates_envs import _actions
    ws, adam = workspace, _bearer("adam", workspace)
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert PRINCIPAL_EXPECTED[key] in _actions(db)[check.seen:], key
        check.seen = len(_actions(db))
        hit.add(key)
        return resp.json()["data"]
    check.seen = len(_actions(db))
    pid = check(("POST", "/v1/oadev/principals"), _issue(client, ws, adam, "reminders"))["principal"]["id"]
    check(("POST", "/v1/oadev/principals/{pid}/rotate"),
          client.post(f"/v1/oadev/principals/{pid}/rotate", json={"network": ws["id"]}, headers=adam))
    check(("DELETE", "/v1/oadev/principals/{pid}"), client.delete(f"/v1/oadev/principals/{pid}?network={ws['id']}", headers=adam))
    assert hit == set(PRINCIPAL_EXPECTED)
    # the token never lands in the audit trail
    db.expire_all()
    assert all("oap_" not in str(r.diff or "") or "token_prefix" in str(r.diff) for r in db.execute(select(AuditLog)).scalars())
