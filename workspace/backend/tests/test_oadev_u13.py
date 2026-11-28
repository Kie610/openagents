# -*- coding: utf-8 -*-
"""OAdev fork — U13 agent management: which agent, on which machine, in which projects (Kie 2026-11-28 J1–J5)."""

from datetime import datetime, timedelta, timezone

from app.models import Node, WorkspaceMember
from tests.test_visibility import _bearer, _join, people  # noqa: F401
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task


def _machine(db, ws, name, fresh=True):
    n = Node(workspace_id=ws["id"], node_key=f"key-{name}", name=name, hostname=name.lower() + ".local", os="win32",
             launcher_version="0.9.1", status="online",
             last_heartbeat=datetime.now(timezone.utc) - (timedelta(seconds=5) if fresh else timedelta(hours=2)))
    db.add(n)
    db.flush()
    return n


def test_directory_shows_each_agent_with_its_machine_projects_and_open_tasks(client, workspace, db, people):
    ws = workspace
    _join(client, ws, "agent-beta")
    pid, alpha_mid, _ = _setup(client, ws)          # agent-alpha is in the project
    adam = _bearer("adam", ws)
    _task(client, ws, adam, pid, alpha_mid, title="作業 1")
    _task(client, ws, adam, pid, alpha_mid, title="作業 2")
    nuc, desk = _machine(db, ws, "NucBoxG5"), _machine(db, ws, "KieDesktop", fresh=False)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-alpha")
               .values(node_id=nuc.id, model="claude-opus-5-5", working_dir="C:/work/alpha", server_host="nucbox"))
    # owned by adam, so visible to him (a personal agent of someone else is hidden by the upstream rule)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-beta").values(node_id=desk.id, owner_email="adam@acme.test"))
    db.commit()
    r = client.get("/v1/oadev/agents", params={"network": ws["id"]}, headers=adam)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    by = {a["name"]: a for a in d["agents"]}
    a = by["agent-alpha"]
    assert a["node_name"] == "NucBoxG5" and a["model"] == "claude-opus-5-5" and a["working_dir"] == "C:/work/alpha"
    assert [p["name"] for p in a["projects"]] and a["projects"][0]["open_tasks"] == 2 and a["open_tasks"] == 2
    assert by["agent-beta"]["node_name"] == "KieDesktop" and by["agent-beta"]["projects"] == []
    m = {x["name"]: x for x in d["machines"]}
    assert m["NucBoxG5"]["online"] is True and m["KieDesktop"]["online"] is False and m["NucBoxG5"]["agents"] == 1
    # the member picker says which machine too
    c = client.get(f"/v1/projects/{pid}/member-candidates", params={"network": ws["id"]}, headers=adam).json()["data"]
    assert {x["ref"]: x["node_name"] for x in c["agents"]}["agent-beta"] == "KieDesktop"


def test_an_external_agent_has_no_machine_and_hidden_agents_stay_hidden(client, workspace, db, people):
    ws = workspace
    _join(client, ws, "agent-beta")
    _setup(client, ws)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-beta")
               .values(agent_type="muse", last_heartbeat=None, status="offline", owner_email="adam@acme.test"))
    db.commit()
    adam = _bearer("adam", ws)
    by = {a["name"]: a for a in client.get("/v1/oadev/agents", params={"network": ws["id"]}, headers=adam).json()["data"]["agents"]}
    assert by["agent-beta"]["presence"] == "external" and by["agent-beta"]["external"] is True and by["agent-beta"]["node_name"] is None
    # the upstream visibility rule: an agent hidden from this person is not listed
    from app.services import access_model
    orig = access_model.hidden_agent_names
    access_model.hidden_agent_names = lambda *a, **k: {"agent-beta"}
    try:
        names = [a["name"] for a in client.get("/v1/oadev/agents", params={"network": ws["id"]}, headers=adam).json()["data"]["agents"]]
    finally:
        access_model.hidden_agent_names = orig
    assert "agent-beta" not in names and "agent-alpha" in names


def _candidates(client, ws, pid, who):
    c = client.get(f"/v1/projects/{pid}/member-candidates", params={"network": ws["id"]}, headers=_bearer(who, ws))
    assert c.status_code == 200, c.text
    return {x["ref"] for x in c.json()["data"]["agents"]}


def test_someone_elses_personal_agent_is_a_candidate_only_when_its_owner_lets_others_run_it(client, workspace, db, people):
    """Kie 2026-11-29: personal agents are not offered, except those whose owner lets other members run them
    (the upstream "act" right: a grant to the person, a group they are in, or everyone)."""
    from app.models import ResourceGrant
    from app.services.access_model import get_or_create_builtin_groups
    ws = workspace
    for n in ("agent-beta", "agent-gamma"):
        _join(client, ws, n)
    pid, _, _ = _setup(client, ws)          # agent-alpha is in the project
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name.in_(["agent-beta", "agent-alpha"]))
               .values(owner_email="mia@acme.test"))
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-gamma").values(owner_email=None))
    db.execute(ResourceGrant.__table__.delete().where(ResourceGrant.resource_kind == "agent"))
    db.commit()
    got = _candidates(client, ws, pid, "adam")
    assert "agent-beta" not in got            # mia's personal agent, not opened to others
    assert "agent-gamma" in got               # no owner: not a personal agent
    assert "agent-alpha" in got               # already in the project: always listed (the team screen reads it)
    assert "agent-beta" in _candidates(client, ws, pid, "mia")   # the owner sees her own

    def grant(gkind, gid, rights):
        g = ResourceGrant(workspace_id=ws["id"], resource_kind="agent", resource_id="agent-beta", grantee_kind=gkind,
                          grantee_id=gid, rights=list(rights), granted_by="mia@acme.test")
        db.add(g)
        db.commit()
        return g
    g = grant("human", "adam@acme.test", ["read"])            # seeing is not running
    assert "agent-beta" not in _candidates(client, ws, pid, "adam")
    db.delete(g)
    db.commit()
    g = grant("human", "adam@acme.test", ["read", "act"])     # allowed to run: offered
    assert "agent-beta" in _candidates(client, ws, pid, "adam")
    db.delete(g)
    db.commit()
    everyone = get_or_create_builtin_groups(db, ws["id"])["everyone"]
    db.commit()
    grant("group", everyone.id, ["read", "act"])               # opened to everyone
    assert "agent-beta" in _candidates(client, ws, pid, "adam")
