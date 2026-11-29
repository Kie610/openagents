# -*- coding: utf-8 -*-
"""OAdev fork — prototype 6: audit log. Route coverage (every mutating fork
route writes an audit row), diffs, survival after deletes, no row on a lost
race, reminders as system actor, and the read API (rights, filters, cursor)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.oadev.models import AuditLog, ProjectAssignment, ProjectTask
from app.oadev.projects_router import router

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _add_member, _agent, _project
from tests.test_oadev_reminders import _fresh_channel, _run, _setup
from tests.test_oadev_tasks import _task, _tact

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# Mutating routes that do not write audit rows, and why.
EXEMPT = {
    ("POST", "/v1/oadev/usage"): "telemetry; each row keeps reported_by in usage_records",
    ("POST", "/v1/oadev/reminders/run"): "audited per step only when something is sent (test below)",
}
# route -> the action its successful call must record
EXPECTED = {
    ("POST", "/v1/projects"): "project.create",
    ("PATCH", "/v1/projects/{project_id}"): "project.update",
    ("POST", "/v1/projects/{project_id}/members"): "member.add",
    ("DELETE", "/v1/projects/{project_id}/members/{kind}/{ref}"): "member.remove",
    ("POST", "/v1/projects/{project_id}/channels"): "channel.link",
    ("DELETE", "/v1/projects/{project_id}/channels/{channel_name}"): "channel.unlink",
    ("POST", "/v1/projects/{project_id}/assignments"): "assignment.create",
    ("PATCH", "/v1/projects/{project_id}/assignments/{assignment_id}"): "assignment.update",
    ("POST", "/v1/projects/{project_id}/assignments/{assignment_id}/{action}"): "assignment.accept",
    ("DELETE", "/v1/projects/{project_id}/assignments/{assignment_id}"): "assignment.delete",
    ("POST", "/v1/projects/{project_id}/tasks"): "task.create",
    ("PATCH", "/v1/projects/{project_id}/tasks/{task_id}"): "task.update",
    ("POST", "/v1/projects/{project_id}/tasks/{task_id}/{action}"): "task.accept",
    ("DELETE", "/v1/projects/{project_id}/tasks/{task_id}"): "task.delete",
    ("POST", "/v1/projects/{project_id}/docs"): "doc.create",
    ("POST", "/v1/oadev/docs"): "doc.create",
    ("PUT", "/v1/oadev/docs/{doc_ref}"): "doc.update",
    ("DELETE", "/v1/oadev/docs/{doc_ref}"): "doc.archive",
    ("POST", "/v1/oadev/docs/{doc_ref}/supersede"): "doc.supersede",
    ("POST", "/v1/oadev/doc-references"): "docref.create",
    ("DELETE", "/v1/oadev/doc-references/{ref_id}"): "docref.delete",
}
# prototype 7: exercised (one by one, with their audit rows) in tests/test_oadev_workflows.py
WORKFLOW_EXPECTED = {
    ("POST", "/v1/projects/{project_id}/workflows"): "workflow.create",
    ("PUT", "/v1/oadev/workflows/{wid}"): "workflow.update",
    ("DELETE", "/v1/oadev/workflows/{wid}"): "workflow.archive",
    ("POST", "/v1/oadev/workflows/{wid}/runs"): "workflow.run.start",
    ("POST", "/v1/oadev/workflow-runs/{rid}/advance"): "workflow.step.done",
    ("POST", "/v1/oadev/workflow-runs/{rid}/return"): "workflow.step.return",
    ("POST", "/v1/oadev/workflow-runs/{rid}/steps/{key}/skip"): "workflow.step.skip",
    ("POST", "/v1/oadev/workflow-runs/{rid}/abort"): "workflow.run.abort",
}
# prototype 9: exercised one by one in tests/test_oadev_decomposition.py
DECOMP_EXPECTED = {
    ("POST", "/v1/projects/{project_id}/tasks/{task_id}/decompose"): "task.decompose.create",
    ("POST", "/v1/oadev/decompositions/{did}/confirm"): "task.decompose.confirm",
    ("POST", "/v1/oadev/decompositions/{did}/reject"): "task.decompose.reject",
    ("POST", "/v1/projects/{project_id}/tasks/{task_id}/verify"): "task.verify.accepted",
    ("POST", "/v1/projects/{project_id}/tasks/{task_id}/close"): "task.close",
    ("POST", "/v1/oadev/decompositions/{did}/final-check"): "task.final_check.approved",
}
# prototype 10: exercised one by one in tests/test_oadev_templates_envs.py
TEMPLATE_ENV_EXPECTED = {
    ("POST", "/v1/oadev/templates"): "template.create",
    ("PUT", "/v1/oadev/templates/{tid}"): "template.update",
    ("DELETE", "/v1/oadev/templates/{tid}"): "template.archive",
    ("POST", "/v1/oadev/templates/{tid}/expand"): "template.expand",
    ("POST", "/v1/oadev/template-expansions/{xid}/start"): "template.start",
    ("POST", "/v1/projects/{project_id}/tasks/{task_id}/decompose/from-template"): "template.decompose_apply",
    ("POST", "/v1/oadev/envs"): "env.create",
    ("PATCH", "/v1/oadev/envs/{eid}"): "env.update",
    ("DELETE", "/v1/oadev/envs/{eid}"): "env.archive",
    ("POST", "/v1/oadev/envs/{eid}/allocate"): "env.allocate",
    ("POST", "/v1/oadev/env-allocations/{aid}/release"): "env.release",
}
# prototype 11: exercised one by one in tests/test_oadev_skills.py
SKILL_EXPECTED = {
    ("POST", "/v1/oadev/skills"): "skill.create",
    ("PUT", "/v1/oadev/skills/{sid}"): "skill.update",
    ("DELETE", "/v1/oadev/skills/{sid}"): "skill.archive",
    ("POST", "/v1/oadev/skills/sync"): "skill.sync",
    ("POST", "/v1/oadev/skill-bindings"): "skill.bind",
    ("DELETE", "/v1/oadev/skill-bindings/{bid}"): "skill.unbind",
}
# prototype 12: exercised one by one in tests/test_oadev_auth.py
PRINCIPAL_EXPECTED = {
    ("POST", "/v1/oadev/principals"): "principal.issue",
    ("POST", "/v1/oadev/principals/{pid}/rotate"): "principal.rotate",
    ("DELETE", "/v1/oadev/principals/{pid}"): "principal.revoke",
}
# prototype 13: exercised one by one in tests/test_oadev_ui_contracts.py
UI_EXPECTED = {
    ("POST", "/v1/projects/{project_id}/close"): "project.close",      # U9 A-1
    ("POST", "/v1/projects/{project_id}/reopen"): "project.reopen",    # U9 A-1
    ("POST", "/v1/oadev/channels/{channel_id}/threads"): "thread.create",
    ("POST", "/v1/projects/{project_id}/categories"): "category.create",
    ("PATCH", "/v1/projects/{project_id}/categories/{cid}"): "category.update",
    ("DELETE", "/v1/projects/{project_id}/categories/{cid}"): "category.delete",
    ("PUT", "/v1/projects/{project_id}/categories/order"): "category.order",
    ("PUT", "/v1/projects/{project_id}/channels/{channel_id}/category"): "category.move",
    ("POST", "/v1/projects/{project_id}/channels/new"): "channel.link",
}
# U21: a channel's pins (exercised in tests/test_oadev_u21.py)
PIN_EXPECTED = {
    ("POST", "/v1/oadev/channels/{name}/pins"): "message.pin",
    ("DELETE", "/v1/oadev/channels/{name}/pins/{event_id}"): "message.unpin",
}
# U21: a channel's pins (exercised in tests/test_oadev_u21.py)
PIN_EXPECTED = {
    ("POST", "/v1/oadev/channels/{name}/pins"): "message.pin",
    ("DELETE", "/v1/oadev/channels/{name}/pins/{event_id}"): "message.unpin",
}
# U19: the organisation chart (exercised in tests/test_oadev_u19.py)
ORG_EXPECTED = {
    ("POST", "/v1/projects/{project_id}/org/units"): "org.unit.create",
    ("PATCH", "/v1/projects/{project_id}/org/units/{unit_id}"): "org.unit.update",
    ("DELETE", "/v1/projects/{project_id}/org/units/{unit_id}"): "org.unit.delete",
    ("POST", "/v1/projects/{project_id}/org/template"): "org.unit.create",
}
# U3: starting an issue makes the task through the ordinary creation (tests/test_oadev_issues.py)
ISSUE_EXPECTED = {
    ("POST", "/v1/projects/{project_id}/issues/start"): "task.create",
}


def _mutating_routes() -> set:
    out = set()
    for r in router.routes:
        for m in getattr(r, "methods", set()) & MUTATING:
            out.add((m, r.path))
    return out


def _actions(db) -> list:
    db.expire_all()
    return [a for (a,) in db.execute(select(AuditLog.action).order_by(AuditLog.created_at, AuditLog.id)).all()]


def _count(db) -> int:
    db.expire_all()
    return db.execute(select(func.count(AuditLog.id))).scalar_one()


def _rows(db, **where):
    db.expire_all()
    q = select(AuditLog)
    for k, v in where.items():
        q = q.where(getattr(AuditLog, k) == v)
    return db.execute(q.order_by(AuditLog.created_at, AuditLog.id)).scalars().all()


def test_every_mutating_route_is_in_the_table():
    """A new route without an EXPECTED (or EXEMPT) entry fails here (R2-1)."""
    assert _mutating_routes() == (set(EXPECTED) | set(WORKFLOW_EXPECTED) | set(DECOMP_EXPECTED)
                                  | set(TEMPLATE_ENV_EXPECTED) | set(SKILL_EXPECTED) | set(PRINCIPAL_EXPECTED) | set(UI_EXPECTED) | set(PIN_EXPECTED) | set(ORG_EXPECTED)
                                  | set(ISSUE_EXPECTED) | set(EXEMPT))
    # 22 (1-5) + usage + 8 workflow (7) + 6 decomposition (9) + 11 templates / envs (10) + 6 skills (11) + 3 principals (12) + 6 ui (13) + 1 issues (U3) + 2 pins (U21) + 4 org (U19)
    assert len(EXPECTED) + len(WORKFLOW_EXPECTED) + len(DECOMP_EXPECTED) + len(TEMPLATE_ENV_EXPECTED) + len(SKILL_EXPECTED) \
        + len(PRINCIPAL_EXPECTED) + len(UI_EXPECTED) + len(PIN_EXPECTED) + len(ORG_EXPECTED) + len(ISSUE_EXPECTED) + len(EXEMPT) == 73


def test_each_route_writes_its_audit_row(client, workspace, db, people):
    _join(client, workspace, "bit")
    ws, net = workspace, workspace["id"]
    adam, alpha = _bearer("adam", ws), _agent(ws)
    hit = set()

    def step(key, resp, action=None):
        assert resp.status_code == 200, (key, resp.text)
        new = _actions(db)[step.seen:]
        step.seen += len(new)
        want = action or EXPECTED[key]
        assert want in new, (key, new)
        hit.add(key)
        return resp.json()["data"]
    step.seen = _count(db)

    pid = step(("POST", "/v1/projects"), client.post("/v1/projects", json={"network": net, "name": "Audit"}, headers=adam))["id"]
    step(("PATCH", "/v1/projects/{project_id}"),
         client.patch(f"/v1/projects/{pid}", json={"network": net, "code_location": "/repo"}, headers=adam))
    d = step(("POST", "/v1/projects/{project_id}/members"),
             client.post(f"/v1/projects/{pid}/members", json={"network": net, "kind": "agent", "ref": "agent-alpha"},
                         headers=adam))
    mid = [m["id"] for m in d["members"] if m["ref"] == "agent-alpha"][0]
    ch = _fresh_channel(client, ws, "audit-ch")
    step(("POST", "/v1/projects/{project_id}/channels"),
         client.post(f"/v1/projects/{pid}/channels", json={"network": net, "channel": ch}, headers=adam))
    d = step(("POST", "/v1/projects/{project_id}/assignments"),
             client.post(f"/v1/projects/{pid}/assignments", json={"network": net, "phase": "test", "member_id": mid},
                         headers=adam))
    aid = d["assignments"][0]["id"]
    step(("PATCH", "/v1/projects/{project_id}/assignments/{assignment_id}"),
         client.patch(f"/v1/projects/{pid}/assignments/{aid}", json={"network": net, "note": "n"}, headers=adam))
    step(("POST", "/v1/projects/{project_id}/assignments/{assignment_id}/{action}"),
         client.post(f"/v1/projects/{pid}/assignments/{aid}/accept", json={"network": net}, headers=alpha))
    step(("DELETE", "/v1/projects/{project_id}/assignments/{assignment_id}"),
         client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={net}", headers=adam))
    tid = step(("POST", "/v1/projects/{project_id}/tasks"), _task(client, ws, adam, pid, mid))["task"]["id"]
    step(("PATCH", "/v1/projects/{project_id}/tasks/{task_id}"),
         client.patch(f"/v1/projects/{pid}/tasks/{tid}", json={"network": net, "title": "Renamed"}, headers=adam))
    step(("POST", "/v1/projects/{project_id}/tasks/{task_id}/{action}"), _tact(client, ws, alpha, pid, tid, "accept"))
    doc = step(("POST", "/v1/projects/{project_id}/docs"),
               client.post(f"/v1/projects/{pid}/docs", json={"network": net, "kind": "reference", "title": "D",
                                                             "body": "b1"}, headers=adam))["doc"]["id"]
    shared = step(("POST", "/v1/oadev/docs"),
                  client.post("/v1/oadev/docs", json={"network": net, "kind": "reference", "title": "S", "body": "s"},
                              headers=adam))["doc"]["id"]
    step(("PUT", "/v1/oadev/docs/{doc_ref}"),
         client.put(f"/v1/oadev/docs/{doc}", json={"network": net, "expected_version": 1, "body": "b2"}, headers=adam))
    step(("POST", "/v1/oadev/docs/{doc_ref}/supersede"),
         client.post(f"/v1/oadev/docs/{shared}/supersede", json={"network": net, "superseded_by": doc}, headers=adam))
    rid = step(("POST", "/v1/oadev/doc-references"),
               client.post("/v1/oadev/doc-references", json={"network": net, "from_kind": "task", "from_id": tid,
                                                              "to_doc": doc}, headers=alpha))["reference"]["id"]
    step(("DELETE", "/v1/oadev/doc-references/{ref_id}"),
         client.delete(f"/v1/oadev/doc-references/{rid}?network={net}", headers=alpha))
    step(("DELETE", "/v1/projects/{project_id}/tasks/{task_id}"),
         client.delete(f"/v1/projects/{pid}/tasks/{tid}?network={net}", headers=adam))
    step(("DELETE", "/v1/oadev/docs/{doc_ref}"), client.delete(f"/v1/oadev/docs/{doc}?network={net}", headers=adam))
    step(("DELETE", "/v1/projects/{project_id}/members/{kind}/{ref}"),
         client.delete(f"/v1/projects/{pid}/members/agent/agent-alpha?network={net}", headers=adam))
    step(("DELETE", "/v1/projects/{project_id}/channels/{channel_name}"),
         client.delete(f"/v1/projects/{pid}/channels/{ch}?network={net}", headers=adam))
    assert hit == set(EXPECTED)


class TestDiffs:
    def test_transitions_reassign_and_survival_after_delete(self, client, workspace, db, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        tid = _task(client, workspace, adam, pid, agent_mid, note="x" * 700).json()["data"]["task"]["id"]
        create = _rows(db, target_id=tid, action="task.create")[0]
        assert create.diff["note"][1] == {"text": "x" * 500, "length": 700}  # clipped, length kept
        assert create.actor_kind == "human" and create.actor_label == "human:adam@acme.test" and create.actor_ref
        _tact(client, workspace, alpha, pid, tid, "accept")
        _tact(client, workspace, alpha, pid, tid, "decline", reason="busy")
        assert _tact(client, workspace, alpha, pid, tid, "start").status_code == 409  # lost: no row
        r = client.patch(f"/v1/projects/{pid}/tasks/{tid}", json={"network": workspace["id"], "member_id": mia_mid},
                         headers=adam)
        assert r.status_code == 200, r.text
        client.delete(f"/v1/projects/{pid}/tasks/{tid}?network={workspace['id']}", headers=adam)
        assert db.get(ProjectTask, tid) is None
        rows = _rows(db, target_id=tid)  # the rows outlive the task (no FK)
        assert [x.action for x in rows] == ["task.create", "task.accept", "task.decline", "task.reassign", "task.delete"]
        acc, dec, rea = rows[1], rows[2], rows[3]
        assert acc.diff == {"status": ["requested", "accepted"]} and acc.actor_kind == "agent"
        assert acc.actor_ref == "agent-alpha" and acc.actor_label == "openagents:agent-alpha"
        assert dec.reason == "busy" and dec.diff == {"status": ["accepted", "declined"]}
        assert rea.diff["member_id"] == [agent_mid, mia_mid] and rea.diff["status"] == ["declined", "requested"]
        assert all(x.project_id == pid for x in rows)

    def test_doc_update_records_version_not_body(self, client, workspace, db, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        doc = client.post(f"/v1/projects/{pid}/docs", json={"network": workspace["id"], "kind": "reference",
                          "title": "T", "body": "secret body v1"}, headers=adam).json()["data"]["doc"]["id"]
        client.put(f"/v1/oadev/docs/{doc}", json={"network": workspace["id"], "expected_version": 1,
                   "body": "secret body v2", "tags": ["a"], "note": "why"}, headers=adam)
        row = _rows(db, target_id=doc, action="doc.update")[0]
        assert row.diff == {"tags": [[], ["a"]], "version": [1, 2]} and row.reason == "why"
        assert "secret" not in str([x.diff for x in _rows(db, target_id=doc)])

    def test_archive_groups_reference_drops_by_request(self, client, workspace, db, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        mk = lambda t: client.post(f"/v1/projects/{pid}/docs", json={"network": workspace["id"], "kind": "reference",  # noqa: E731
                                   "title": t, "body": t}, headers=adam).json()["data"]["doc"]["id"]
        a, b = mk("A"), mk("B")
        client.post("/v1/oadev/doc-references", json={"network": workspace["id"], "from_kind": "doc", "from_id": a,
                    "to_doc": b}, headers=adam)
        client.delete(f"/v1/oadev/docs/{a}?network={workspace['id']}", headers=adam)
        arch = _rows(db, action="doc.archive")[0]
        drop = _rows(db, action="docref.drop")[0]
        assert drop.request_id == arch.request_id and drop.reason == "doc removed"
        assert drop.diff["to_doc_id"] == [b, None]


def test_reminders_audited_as_system_only_when_sent(client, workspace, db, people):
    pid, agent_mid, _ = _setup(client, workspace)
    r = client.post(f"/v1/projects/{pid}/assignments", json={"network": workspace["id"], "phase": "test",
                    "member_id": agent_mid}, headers=_bearer("adam", workspace))
    aid = r.json()["data"]["assignments"][0]["id"]
    row = db.get(ProjectAssignment, aid)
    row.last_transition_at = datetime.now(timezone.utc) - timedelta(hours=25)
    db.commit()
    before = _count(db)
    _run(client, workspace)
    sent = _rows(db, action="reminder.sent")
    assert len(sent) == 1 and sent[0].actor_kind == "system" and sent[0].actor_label == "system:reminders"
    assert sent[0].diff["remind_count"] == [0, 1] and sent[0].project_id == pid
    assert _count(db) == before + 1
    _run(client, workspace)  # nothing due: nothing recorded
    assert _count(db) == before + 1


class TestReadApi:
    def test_rights_filters_and_cursor(self, client, workspace, db, people):
        _join(client, workspace, "bit")
        pid, agent_mid, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        for i in range(3):
            _task(client, workspace, adam, pid, agent_mid, title=f"t{i}")
        net = workspace["id"]
        url = f"/v1/projects/{pid}/audit?network={net}"
        assert client.get(url, headers=_bearer("mia", workspace)).status_code == 403
        assert client.get(url, headers=_agent(workspace)).status_code == 403
        assert client.get(url, headers=_tok(workspace)).status_code == 403
        assert client.get(url, headers=_agent(workspace, "bit")).status_code == 200
        assert client.get(f"/v1/oadev/audit?network={net}", headers=_bearer("mia", workspace)).status_code == 403
        assert client.get(f"/v1/oadev/audit?network={net}", headers=adam).status_code == 200

        got, cursor, pages = [], None, 0
        while True:
            q = f"{url}&action=task.&limit=2" + (f"&cursor={cursor}" if cursor else "")
            data = client.get(q, headers=adam).json()["data"]
            got += data["entries"]
            pages += 1
            cursor = data["next_cursor"]
            if not cursor:
                break
        assert pages == 2 and len(got) == 3 and len({e["id"] for e in got}) == 3
        assert all(e["action"] == "task.create" for e in got)
        assert [e["diff"]["title"][1] for e in got] == ["t2", "t1", "t0"]  # newest first
        data = client.get(f"{url}&actor=human:adam@acme.test&target_kind=project", headers=adam).json()["data"]
        assert [e["action"] for e in data["entries"]] == ["project.create"]
        data = client.get(f"{url}&action=member.add", headers=adam).json()["data"]
        assert len(data["entries"]) == 2 and all(e["target"]["kind"] == "project_member" for e in data["entries"])
        future = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        assert client.get(f"{url}&from={future}", headers=adam).json()["data"]["entries"] == []
        assert client.get(f"{url}&cursor=garbage", headers=adam).status_code == 400

    def test_no_write_routes_for_the_log(self):
        paths = {(m, r.path) for r in router.routes for m in getattr(r, "methods", set())}
        assert not [p for p in paths if "audit" in p[1] and p[0] != "GET"]
