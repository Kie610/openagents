# -*- coding: utf-8 -*-
"""OAdev fork — prototype 10: templates (roles bound at expansion, one-transaction
expansion with a snapshot, start:false, decomposition templates through
create_plan) and execution environments (in_use exclusivity, rights, no
secrets, auto-release on task end, reminders and reconcile)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models import Channel
from app.oadev.models import (AuditLog, Doc, OadevEnvAllocation, OadevExecutionEnv, OadevWorkflowDefinition, Project,
                              ProjectAssignment, ProjectTask)

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent
from tests.test_oadev_audit import TEMPLATE_ENV_EXPECTED
from tests.test_oadev_reminders import BRIEF, _events_for, _run, _setup
from tests.test_oadev_tasks import _task, _tact


def _actions(db):
    db.expire_all()
    return [a for (a,) in db.execute(select(AuditLog.action).order_by(AuditLog.created_at, AuditLog.id)).all()]


def _tmpl(client, ws, headers, kind, body, name="雛形"):
    return client.post("/v1/oadev/templates", json={"network": ws["id"], "kind": kind, "name": name, "body": body},
                       headers=headers)


def _expand(client, ws, headers, tid, name="新しいプロジェクト", **extra):
    return client.post(f"/v1/oadev/templates/{tid}/expand", json={"network": ws["id"], "name": name, **extra},
                       headers=headers)


def _world(client, ws, db):
    """Workspace with adam (admin), mia, vic, agent-alpha, agent-beta, bit; a shared doc and a project doc."""
    _join(client, ws, "bit")
    _join(client, ws, "agent-beta")
    pid, alpha_mid, mia_mid = _setup(client, ws)  # a source project with the BRIEF channel
    adam = _bearer("adam", ws)
    shared = client.post("/v1/oadev/docs", json={"network": ws["id"], "kind": "reference", "title": "開発の決まり",
                         "body": "決まり v1", "slug": "rules"}, headers=adam).json()["data"]["doc"]["id"]
    design = client.post(f"/v1/projects/{pid}/docs", json={"network": ws["id"], "kind": "reference",
                         "title": "設計メモの雛形", "body": "## 目的\n## 範囲"}, headers=adam).json()["data"]["doc"]["id"]
    return pid, alpha_mid, mia_mid, shared, design


def _project_body(shared, design, **over):
    body = {
        "roles": [{"key": "designer", "kind": "agent", "default": "agent-alpha"}, {"key": "reviewer", "kind": "human"}],
        "members": [{"role": "designer", "project_role": "member"}, {"role": "reviewer", "project_role": "member"}],
        "assignments": [{"phase": "design", "role": "designer"}, {"phase": "test", "role": "reviewer"}],
        "tasks": [{"key": "kickoff", "title": "設計メモを書く", "role": "designer", "phase": "design", "channel": "{key}-brief"}],
        "docs": [{"mode": "reference", "doc": shared, "pinned_version": 1}, {"mode": "copy", "doc": design}],
        "channels": [{"name": "{key}-brief", "create": True, "brief": True}, {"name": BRIEF}],
        "workflows": [{"name": "標準の流れ", "steps": [{"key": "d", "phase": "design"}, {"key": "t", "phase": "test"}]}],
    }
    body.update(over)
    return body


class TestTemplates:
    def test_rights_validation_and_versions(self, client, workspace, db, people):
        _, _, _, shared, design = _world(client, workspace, db)
        body = _project_body(shared, design)
        assert _tmpl(client, workspace, _bearer("mia", workspace), "project", body).status_code == 403
        assert _tmpl(client, workspace, _agent(workspace), "project", body).status_code == 403
        assert _tmpl(client, workspace, _agent(workspace, "bit"), "project", body).status_code == 200
        adam = _bearer("adam", workspace)
        bad = _project_body(shared, design, assignments=[{"phase": "design", "role": "nobody"}])
        assert _tmpl(client, workspace, adam, "project", bad).status_code == 400
        bad = _project_body(shared, design, channels=[{"name": "a", "brief": True}, {"name": "b", "brief": True}])
        assert _tmpl(client, workspace, adam, "project", bad).status_code == 400
        assert _tmpl(client, workspace, adam, "decomposition", {"items": [{"key": "a", "title": "A", "assignee": "boss"}]}).status_code == 400
        tid = _tmpl(client, workspace, adam, "project", body).json()["data"]["template"]["id"]
        url = f"/v1/oadev/templates/{tid}"
        assert client.put(url, json={"network": workspace["id"], "description": "x"}, headers=adam).status_code == 400
        r = client.put(url, json={"network": workspace["id"], "expected_version": 1, "description": "改"}, headers=adam)
        assert r.status_code == 200 and r.json()["data"]["template"]["version"] == 2
        assert client.put(url, json={"network": workspace["id"], "expected_version": 1, "name": "x"}, headers=adam).status_code == 409
        assert client.delete(f"{url}?network={workspace['id']}", headers=adam).json()["data"]["template"]["status"] == "archived"
        assert _expand(client, workspace, adam, tid, key="x").status_code == 409

    def test_expand_needs_every_role_then_builds_the_project(self, client, workspace, db, people):
        _, _, _, shared, design = _world(client, workspace, db)
        adam = _bearer("adam", workspace)
        tid = _tmpl(client, workspace, adam, "project", _project_body(shared, design)).json()["data"]["template"]["id"]
        projects = db.execute(select(func.count(Project.id))).scalar_one()
        r = _expand(client, workspace, adam, tid, key="p10")
        assert r.status_code == 400 and "reviewer" in r.json()["message"]
        assert db.execute(select(func.count(Project.id))).scalar_one() == projects   # nothing created
        assert _expand(client, workspace, _agent(workspace), tid, key="p10", bindings={"reviewer": "mia@acme.test"}).status_code == 403
        before = len(_events_for(client, workspace, "agent-alpha"))
        r = _expand(client, workspace, adam, tid, key="p10", bindings={"reviewer": "mia@acme.test"})
        assert r.status_code == 200, r.text
        x, pid = r.json()["data"]["expansion"], r.json()["data"]["project_id"]
        assert x["bindings"] == {"designer": "agent-alpha", "reviewer": "mia@acme.test"}
        p = client.get(f"/v1/projects/{pid}?network={workspace['id']}", headers=adam).json()["data"]
        assert sorted((m["ref"], m["role"]) for m in p["members"]) == [
            ("adam@acme.test", "owner"), ("agent-alpha", "member"), ("mia@acme.test", "member")]
        work = db.get(Channel, db.get(Project, pid).work_channel_id)          # N3: the 作業連絡 channel too
        assert sorted(c["name"] for c in p["channels"]) == sorted(["p10-brief", BRIEF, work.name]) and p["brief_channel"] == "p10-brief"
        assert {a.phase for a in db.execute(select(ProjectAssignment).where(ProjectAssignment.project_id == pid)).scalars()} == {"design", "test"}
        t = db.execute(select(ProjectTask).where(ProjectTask.project_id == pid)).scalars().one()
        assert t.title == "設計メモを書く" and db.get(Channel, t.channel_id).name == "p10-brief"
        copied = db.execute(select(Doc).where(Doc.project_id == pid)).scalars().one()
        assert copied.source_kind == "doc" and copied.source_id == design and copied.current_version == 1
        assert db.execute(select(OadevWorkflowDefinition).where(OadevWorkflowDefinition.project_id == pid)).scalars().one().name == "標準の流れ"
        assert set(x["created"]) >= {"project", "members", "channels", "assignments", "tasks", "docs", "doc_references", "workflows"}
        notices = [e for e in _events_for(client, workspace, "agent-alpha")[before:] if e["metadata"]["oadev"].get("kind") == "template_start"]
        assert len(notices) == 1 and notices[0]["metadata"]["oadev"]["items"] == 2      # assignment + task, one notice
        assert _expand(client, workspace, adam, tid, key="p11", bindings={"reviewer": "mia@acme.test"}).status_code == 409  # name taken
        assert "template.expand" in _actions(db)

    def test_start_false_waits_for_the_owner(self, client, workspace, db, people):
        _, _, _, shared, design = _world(client, workspace, db)
        adam = _bearer("adam", workspace)
        tid = _tmpl(client, workspace, adam, "project", _project_body(shared, design, start=False)).json()["data"]["template"]["id"]
        r = _expand(client, workspace, adam, tid, name="後で始める", key="later", bindings={"reviewer": "mia@acme.test"})
        x, pid = r.json()["data"]["expansion"], r.json()["data"]["project_id"]
        assert x["started"] is False
        assert db.execute(select(func.count(ProjectTask.id)).where(ProjectTask.project_id == pid)).scalar_one() == 0
        url = f"/v1/oadev/template-expansions/{x['id']}/start"
        assert client.post(url, json={"network": workspace["id"]}, headers=_agent(workspace)).status_code == 403
        assert client.post(url, json={"network": workspace["id"]}, headers=adam).status_code == 200
        assert db.execute(select(func.count(ProjectTask.id)).where(ProjectTask.project_id == pid)).scalar_one() == 1
        assert client.post(url, json={"network": workspace["id"]}, headers=adam).status_code == 409

    def test_decomposition_template_goes_through_create_plan(self, client, workspace, db, people):
        _, _, _, shared, design = _world(client, workspace, db)
        adam, alpha, bit = _bearer("adam", workspace), _agent(workspace), _agent(workspace, "bit")
        dt = _tmpl(client, workspace, adam, "decomposition", {"items": [
            {"key": "a", "title": "設計", "assignee": {"phase": "design"}, "requirement": "設計を固める"},
            {"key": "b", "title": "下調べ", "assignee": "self"},
            {"key": "c", "title": "レビュー", "assignee": {"role": "reviewer"}, "requirement": "人の目"}],
            "final_check": "none"}, name="設計→レビュー").json()["data"]["template"]["id"]
        tid = _tmpl(client, workspace, adam, "project", _project_body(shared, design, decompositions=[dt])).json()["data"]["template"]["id"]
        pid = _expand(client, workspace, adam, tid, key="dt", bindings={"reviewer": "mia@acme.test"}).json()["data"]["project_id"]
        members = {m["ref"]: m["id"] for m in client.get(f"/v1/projects/{pid}?network={workspace['id']}", headers=adam).json()["data"]["members"]}
        parent = _task(client, workspace, bit, pid, members["agent-alpha"], title="親").json()["data"]["task"]["id"]
        _tact(client, workspace, alpha, pid, parent, "accept")
        url = f"/v1/projects/{pid}/tasks/{parent}/decompose/from-template"
        r = client.post(url, json={"network": workspace["id"], "template_id": dt}, headers=alpha)
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["confirmation_raised"] is True                       # c goes to mia: Q2 applies through create_plan
        assert d["decomposition"]["final_check"]["level"] == "agent"  # an agent's parent: never below the plan level
        assert {i["key"]: i["assignee"] for i in d["decomposition"]["items"]} == {
            "a": "agent-alpha", "b": "agent-alpha", "c": "mia@acme.test"}
        assert "template.decompose_apply" in _actions(db)
        # a person's parent: the template's final_check "none" cannot waive the person's check from an agent
        p2 = _task(client, workspace, adam, pid, members["agent-alpha"], title="人の親").json()["data"]["task"]["id"]
        _tact(client, workspace, alpha, pid, p2, "accept")
        r = client.post(f"/v1/projects/{pid}/tasks/{p2}/decompose/from-template", json={"network": workspace["id"], "template_id": dt},
                        headers=alpha)
        assert r.status_code == 403
        # no expansion in the source project: the role cannot be resolved
        spid = db.execute(select(Project.id).where(Project.name == "OpenAgents dev")).scalar_one()
        p3 = _task(client, workspace, bit, spid, _add_member(client, workspace, spid, "agent", "agent-beta"), title="x").json()["data"]["task"]["id"]
        _tact(client, workspace, _agent(workspace, "agent-beta"), spid, p3, "accept")
        r = client.post(f"/v1/projects/{spid}/tasks/{p3}/decompose/from-template", json={"network": workspace["id"], "template_id": dt},
                        headers=_agent(workspace, "agent-beta"))
        assert r.status_code == 400


def _env(client, ws, headers, name="oadev-p1", **extra):
    return client.post("/v1/oadev/envs", json={"network": ws["id"], "name": name, "kind": "dev-stack", **extra}, headers=headers)


def _alloc(client, ws, headers, eid, pid, **extra):
    return client.post(f"/v1/oadev/envs/{eid}/allocate", json={"network": ws["id"], "project_id": pid, **extra}, headers=headers)


class TestEnvs:
    def test_registration_rights_and_no_secrets(self, client, workspace, db, people):
        _join(client, workspace, "bit")
        _setup(client, workspace)
        adam = _bearer("adam", workspace)
        assert _env(client, workspace, _bearer("mia", workspace)).status_code == 403
        assert _env(client, workspace, _agent(workspace)).status_code == 403
        assert _env(client, workspace, adam, ref="token=abcdefgh12345678").status_code == 400
        assert _env(client, workspace, adam, location="https://user:pw@host/x").status_code == 400
        assert _env(client, workspace, adam, ref="ghp_" + "a" * 30).status_code == 400
        assert _env(client, workspace, adam, kind="Dev Stack").status_code == 400
        r = _env(client, workspace, _agent(workspace, "bit"), location="NUCBOX WSL docker",
                 ref="/mnt/c/LLM_WorkSpace/oadev-p1-secrets/acceptance-access.md")
        assert r.status_code == 200 and "dev-stack" in r.json()["data"]["kinds"]
        assert _env(client, workspace, adam).status_code == 409   # same name

    def test_exclusivity_rights_and_force_release(self, client, workspace, db, people):
        _join(client, workspace, "bit")
        _join(client, workspace, "agent-beta")
        pid, alpha_mid, mia_mid = _setup(client, workspace)
        beta_mid = _add_member(client, workspace, pid, "agent", "agent-beta")
        adam, alpha, beta = _bearer("adam", workspace), _agent(workspace), _agent(workspace, "agent-beta")
        eid = _env(client, workspace, adam).json()["data"]["env"]["id"]
        r = _alloc(client, workspace, alpha, eid, pid)
        assert r.status_code == 200 and r.json()["data"]["env"]["in_use"] == 1
        aid = r.json()["data"]["allocation"]["id"]
        r = _alloc(client, workspace, beta, eid, pid)
        assert r.status_code == 409 and r.json()["data"]["env"]["allocations"][0]["holder"] == "agent-alpha"
        assert _alloc(client, workspace, alpha, eid, pid, member_id=mia_mid).status_code == 403   # for someone else
        assert client.patch(f"/v1/oadev/envs/{eid}", json={"network": workspace["id"], "capacity": 1}, headers=adam).status_code == 200
        assert client.delete(f"/v1/oadev/envs/{eid}?network={workspace['id']}", headers=adam).status_code == 409   # in use
        rel = f"/v1/oadev/env-allocations/{aid}/release"
        assert client.post(rel, json={"network": workspace["id"]}, headers=beta).status_code == 403
        assert client.post(rel, json={"network": workspace["id"]}, headers=adam).status_code == 400   # forced: reason
        before = len(_events_for(client, workspace, "agent-alpha"))
        assert client.post(rel, json={"network": workspace["id"], "reason": "試作の受け入れで使う"}, headers=adam).status_code == 200
        assert client.post(rel, json={"network": workspace["id"], "reason": "x"}, headers=adam).status_code == 409
        assert [e["metadata"]["oadev"]["kind"] for e in _events_for(client, workspace, "agent-alpha")[before:]] == ["env_release"]
        assert "env.force_release" in _actions(db)
        r = _alloc(client, workspace, beta, eid, pid)
        assert r.status_code == 200 and r.json()["data"]["env"]["in_use"] == 1
        # capacity 2 lets a second holder in; never below what is in use
        assert client.patch(f"/v1/oadev/envs/{eid}", json={"network": workspace["id"], "capacity": 2}, headers=adam).status_code == 200
        assert _alloc(client, workspace, alpha, eid, pid).status_code == 200
        assert client.patch(f"/v1/oadev/envs/{eid}", json={"network": workspace["id"], "capacity": 1}, headers=adam).status_code == 409

    def test_in_use_is_the_guard_and_reconcile_fixes_drift(self, client, workspace, db, people):
        pid, _, _ = _setup(client, workspace)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        eid = _env(client, workspace, adam).json()["data"]["env"]["id"]
        e = db.get(OadevExecutionEnv, eid)
        e.in_use = 1   # as if a concurrent allocation won
        db.commit()
        assert _alloc(client, workspace, alpha, eid, pid).status_code == 409
        acts = _run(client, workspace)
        assert [a for a in acts if a.get("kind") == "env"] == [{"kind": "env", "env_id": eid, "step": "reconciled", "in_use": 0}]
        assert _alloc(client, workspace, alpha, eid, pid).status_code == 200

    def test_task_end_releases_and_expiry_only_reminds(self, client, workspace, db, people):
        pid, alpha_mid, _ = _setup(client, workspace)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        eid = _env(client, workspace, adam).json()["data"]["env"]["id"]
        tid = _task(client, workspace, adam, pid, alpha_mid, title="環境を使う").json()["data"]["task"]["id"]
        _alloc(client, workspace, alpha, eid, pid, task_id=tid)
        for a in ("accept", "start", "complete"):
            _tact(client, workspace, alpha, pid, tid, a)
        db.expire_all()
        assert db.get(OadevExecutionEnv, eid).in_use == 0
        assert db.execute(select(OadevEnvAllocation)).scalars().one().release_reason == "task done"
        t2 = _task(client, workspace, adam, pid, alpha_mid, title="消す").json()["data"]["task"]["id"]
        _alloc(client, workspace, alpha, eid, pid, task_id=t2)
        client.delete(f"/v1/projects/{pid}/tasks/{t2}?network={workspace['id']}", headers=adam)
        db.expire_all()
        assert db.get(OadevExecutionEnv, eid).in_use == 0
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        aid = _alloc(client, workspace, alpha, eid, pid, expires_at=past).json()["data"]["allocation"]["id"]
        acts = [a for a in _run(client, workspace) if a.get("kind") == "env"]
        assert acts == [{"kind": "env", "allocation_id": aid, "step": "remind"}]
        db.expire_all()
        assert db.get(OadevEnvAllocation, aid).status == "active"     # expiry never releases
        assert sorted(set(_actions(db)) & {"env.auto_release", "env.reminded"}) == ["env.auto_release", "env.reminded"]


def test_every_template_and_env_route_writes_audit(client, workspace, db, people):
    ws = workspace
    _, _, _, shared, design = _world(client, ws, db)
    adam, alpha = _bearer("adam", ws), _agent(ws)
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert TEMPLATE_ENV_EXPECTED[key] in _actions(db)[check.seen:], key
        check.seen = len(_actions(db))
        hit.add(key)
        return resp.json()["data"]
    check.seen = len(_actions(db))
    dt = check(("POST", "/v1/oadev/templates"), _tmpl(client, ws, adam, "decomposition",
               {"items": [{"key": "a", "title": "A", "assignee": "self"}]}))["template"]["id"]
    tid = _tmpl(client, ws, adam, "project", _project_body(shared, design, start=False)).json()["data"]["template"]["id"]
    check(("PUT", "/v1/oadev/templates/{tid}"),
          client.put(f"/v1/oadev/templates/{tid}", json={"network": ws["id"], "expected_version": 1, "description": "d"}, headers=adam))
    d = check(("POST", "/v1/oadev/templates/{tid}/expand"),
              _expand(client, ws, adam, tid, key="cov", bindings={"reviewer": "mia@acme.test"}))
    pid = d["project_id"]
    check(("POST", "/v1/oadev/template-expansions/{xid}/start"),
          client.post(f"/v1/oadev/template-expansions/{d['expansion']['id']}/start", json={"network": ws["id"]}, headers=adam))
    members = {m["ref"]: m["id"] for m in client.get(f"/v1/projects/{pid}?network={ws['id']}", headers=adam).json()["data"]["members"]}
    parent = _task(client, ws, adam, pid, members["agent-alpha"], title="親").json()["data"]["task"]["id"]
    _tact(client, ws, alpha, pid, parent, "accept")
    check(("POST", "/v1/projects/{project_id}/tasks/{task_id}/decompose/from-template"),
          client.post(f"/v1/projects/{pid}/tasks/{parent}/decompose/from-template",
                      json={"network": ws["id"], "template_id": dt}, headers=alpha))
    check(("DELETE", "/v1/oadev/templates/{tid}"), client.delete(f"/v1/oadev/templates/{tid}?network={ws['id']}", headers=adam))
    eid = check(("POST", "/v1/oadev/envs"), _env(client, ws, adam))["env"]["id"]
    check(("PATCH", "/v1/oadev/envs/{eid}"), client.patch(f"/v1/oadev/envs/{eid}", json={"network": ws["id"], "note": "n"}, headers=adam))
    aid = check(("POST", "/v1/oadev/envs/{eid}/allocate"), _alloc(client, ws, alpha, eid, pid))["allocation"]["id"]
    check(("POST", "/v1/oadev/env-allocations/{aid}/release"),
          client.post(f"/v1/oadev/env-allocations/{aid}/release", json={"network": ws["id"]}, headers=alpha))
    check(("DELETE", "/v1/oadev/envs/{eid}"), client.delete(f"/v1/oadev/envs/{eid}?network={ws['id']}", headers=adam))
    assert hit == set(TEMPLATE_ENV_EXPECTED)
