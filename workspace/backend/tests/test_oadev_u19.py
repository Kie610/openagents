# -*- coding: utf-8 -*-
"""OAdev fork — U19 (Kie 2026-11-29, k020): a project's organisation chart and team mentions.

A role always has a representative (a phase role reads it from the phase's assignment when assigned); the handle is
unique and never an agent's name or a person's mention key; at most 5 levels, no cycles; @<role> in a project
channel reaches the representative only — an agent is woken, a person is mentioned, nobody → the post says so."""
from sqlalchemy import select

from app.models import WorkspaceMember
from app.oadev.models import AuditLog, OadevOrgUnit

from tests.test_visibility import _bearer, _join, _tok, people  # noqa: F401
from tests.test_oadev_assignments import _add_member
from tests.test_oadev_reminders import BRIEF, _setup
from tests.test_oadev_routing import _passive


def _org(client, ws, pid, headers=None):
    r = client.get(f"/v1/projects/{pid}/org?network={ws['id']}", headers=headers or _tok(ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _unit(client, ws, pid, headers, **body):
    return client.post(f"/v1/projects/{pid}/org/units", json={"network": ws["id"], **body}, headers=headers)


def _patch(client, ws, pid, uid, headers, **body):
    return client.patch(f"/v1/projects/{pid}/org/units/{uid}", json={"network": ws["id"], **body}, headers=headers)


def _by(data, name):
    return next(u for u in data["units"] if u["name"] == name)


def _post(client, ws, content, by="adam"):
    r = client.post("/v1/events", json={
        "type": "workspace.message.posted", "source": f"human:{by}", "target": f"channel/{BRIEF}", "network": ws["id"],
        "payload": {"content": content, "message_type": "chat", "sender_email": f"{by}@acme.test"}}, headers=_tok(ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_default_template_and_the_phase_assignment_is_the_representative(client, workspace, db, people):
    ws = workspace
    pid, agent_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    assert _org(client, ws, pid)["template"]["applicable"] is True
    # only the project's editors change the organisation
    assert client.post(f"/v1/projects/{pid}/org/template", json={"network": ws["id"]},
                       headers=_bearer("mia", ws)).status_code == 403
    r = client.post(f"/v1/projects/{pid}/org/template",
                    json={"network": ws["id"], "representatives": {"research": agent_mid}}, headers=adam)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    top = _by(data, "オーケストレーター")
    assert top["parent_id"] is None and top["phase"] == "hearing"
    assert sorted(u["name"] for u in data["units"] if u["parent_id"] == top["id"]) == sorted(["設計", "実装", "テスト", "調査"])
    assert _by(data, "調査")["representative"]["ref"] == "agent-alpha"
    assert _by(data, "設計")["representative"]["ref"] == "adam@acme.test"      # the applying person, until changed
    assert data["template"]["applicable"] is False
    assert client.post(f"/v1/projects/{pid}/org/template", json={"network": ws["id"]}, headers=adam).status_code == 409
    # the phase's assignment is the representative once there is one; the role then follows it
    r = client.post(f"/v1/projects/{pid}/assignments",
                    json={"network": ws["id"], "phase": "design", "member_id": mia_mid}, headers=adam)
    assert r.status_code == 200, r.text
    d = _by(_org(client, ws, pid), "設計")
    assert d["representative"]["ref"] == "mia@acme.test" and d["representative_from"] == "assignment"
    assert d["assignment_status"] == "requested"
    assert _patch(client, ws, pid, d["id"], adam, member_id=agent_mid).status_code == 409
    assert db.query(AuditLog).filter(AuditLog.action == "org.unit.create").count() == 5


def test_roles_handles_depth_cycles_and_removal(client, workspace, db, people):
    ws = workspace
    pid, agent_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    assert _unit(client, ws, pid, adam, name="レビュー").status_code == 400                    # no representative
    assert _unit(client, ws, pid, adam, name="agent-alpha", member_id=agent_mid).status_code == 409   # an agent's name
    assert _unit(client, ws, pid, adam, name="窓口", handle="mia", member_id=agent_mid).status_code == 409   # a person
    assert _unit(client, ws, pid, adam, name="窓口", handle="窓 口", member_id=agent_mid).status_code == 400
    assert _unit(client, ws, pid, adam, name="窓口", phase="nope", member_id=agent_mid).status_code == 400
    r = _unit(client, ws, pid, adam, name="L1", member_id=agent_mid)
    assert r.status_code == 200, r.text
    assert _unit(client, ws, pid, adam, name="X", handle="l1", member_id=agent_mid).status_code == 409   # duplicate
    parent = _by(r.json()["data"], "L1")["id"]
    ids = [parent]
    for n in ("L2", "L3", "L4", "L5"):
        r = _unit(client, ws, pid, adam, name=n, parent_id=ids[-1], member_id=mia_mid)
        assert r.status_code == 200, r.text
        ids.append(_by(r.json()["data"], n)["id"])
    assert _unit(client, ws, pid, adam, name="L6", parent_id=ids[-1], member_id=mia_mid).status_code == 400   # 6 levels
    # never under itself or its own roles
    assert _patch(client, ws, pid, ids[1], adam, parent_id=ids[3]).status_code == 400
    assert _patch(client, ws, pid, ids[1], adam, parent_id=ids[1]).status_code == 400
    r = _unit(client, ws, pid, adam, name="Y", member_id=mia_mid)
    y = _by(r.json()["data"], "Y")["id"]
    _unit(client, ws, pid, adam, name="Y2", parent_id=y, member_id=mia_mid)
    assert _patch(client, ws, pid, y, adam, parent_id=ids[3]).status_code == 400   # Y + Y2 under level 4 → 6
    r = _patch(client, ws, pid, ids[4], adam, parent_id=y, name="五", handle="五")
    assert r.status_code == 200, r.text
    assert _by(r.json()["data"], "五")["parent_id"] == y
    # a role with roles under it is not removed; a leaf is
    assert client.delete(f"/v1/projects/{pid}/org/units/{y}?network={ws['id']}", headers=adam).status_code == 409
    leaf = _by(_org(client, ws, pid), "Y2")["id"]
    assert client.delete(f"/v1/projects/{pid}/org/units/{leaf}?network={ws['id']}", headers=adam).status_code == 200
    # a representative stays a member until the role names someone else
    r = client.delete(f"/v1/projects/{pid}/members/human/mia@acme.test?network={ws['id']}", headers=adam)
    assert r.status_code == 409 and "represents a role" in r.text
    actions = {a for (a,) in db.execute(select(AuditLog.action)).all()}
    assert {"org.unit.create", "org.unit.update", "org.unit.delete"} <= actions


def test_a_team_mention_reaches_the_representative_only(client, workspace, db, people):
    ws = workspace
    _join(client, ws, "agent-beta")
    pid, agent_mid, mia_mid = _setup(client, ws)
    beta_mid = _add_member(client, ws, pid, "agent", "agent-beta")
    adam = _bearer("adam", ws)
    _passive(db, ["agent-alpha"])
    assert _unit(client, ws, pid, adam, name="調査", member_id=beta_mid).status_code == 200
    assert _unit(client, ws, pid, adam, name="レビュー", member_id=mia_mid).status_code == 200
    # an agent on the role: woken (and joined), nobody else; CJK text needs no space after the mention
    d = _post(client, ws, "@調査お願いします")
    meta = d["metadata"]
    assert meta["target_agents"] == ["agent-beta"] and meta["oadev_routing"]["rule"] == "team"
    assert meta["oadev_team"][0]["name"] == "調査" and meta["oadev_team"][0]["representative"]["ref"] == "agent-beta"
    # a person on the role: mentioned (inbox), no agent woken
    d = _post(client, ws, "@レビュー 見てください")
    assert d["metadata"]["target_agents"] == ["__no_response__"]
    assert "mia@acme.test" in d["payload"]["mentioned_humans"]
    # the preview says the same before sending
    r = client.get(f"/v1/oadev/routing/preview?network={ws['id']}&channel={BRIEF}&content=@調査", headers=adam)
    p = r.json()["data"]
    assert p["rule"] == "team" and p["targets"] == ["agent-beta"] and p["teams"][0]["handle"] == "調査"
    # nobody usable on the role (the agent left the workspace): nobody is woken and the post says so
    wm = db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws["id"],
                                                  WorkspaceMember.agent_name == "agent-beta")).scalar_one()
    wm.status = "removed"
    db.commit()
    d = _post(client, ws, "@調査 どうなってる？")
    meta = d["metadata"]
    assert meta["target_agents"] == ["__no_response__"]
    assert meta["oadev_team_missing"][0]["name"] == "調査" and meta["oadev_routing"]["reason"] == "team_missing"
    r = client.get(f"/v1/oadev/routing/preview?network={ws['id']}&channel={BRIEF}&content=@調査", headers=adam)
    assert r.json()["data"]["reason"] == "team_missing" and r.json()["data"]["teams"][0]["representative"] is None
    # a post without a team mention is untouched; a sender cannot write the team notes themselves
    assert "oadev_team" not in _post(client, ws, "調査 の件")["metadata"]
    r = client.post("/v1/events", json={
        "type": "workspace.message.posted", "source": "human:adam", "target": f"channel/{BRIEF}", "network": ws["id"],
        "payload": {"content": "ふつうの投稿", "message_type": "chat", "sender_email": "adam@acme.test"},
        "metadata": {"oadev_team_missing": [{"name": "偽"}], "oadev_team": [{"name": "偽"}]}}, headers=_tok(ws))
    m = r.json()["data"]["metadata"]
    assert "oadev_team" not in m and "oadev_team_missing" not in m


def test_a_new_project_can_start_with_the_default_organisation(client, workspace, db, people):
    ws = workspace
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "U19 新規", "org_template": True},
                    headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["id"]
    units = _org(client, ws, pid)["units"]
    assert len(units) == 5 and all(u["representative"]["ref"] == "adam@acme.test" for u in units)
    r = client.post("/v1/projects", json={"network": ws["id"], "name": "U19 なし"}, headers=_bearer("adam", ws))
    assert _org(client, ws, r.json()["data"]["id"])["units"] == []
    assert db.query(OadevOrgUnit).count() == 5
