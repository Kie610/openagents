# -*- coding: utf-8 -*-
"""OAdev fork — projects API (prototype 1): CRUD, permissions, member and
channel linking, private-channel hiding, and fork-table schema consistency."""

import ast
from pathlib import Path

from app.database import Base
from app.models import User, WorkspaceMember, WorkspaceMembership

# adam = admin, mia = member, vic = viewer (workspace roles); stubs from M1.
from tests.test_visibility import _bearer, _claims, _create_thread, _tok, no_push, people  # noqa: F401


def _add_guest(db, workspace, people, name="gus"):
    """A signed-in guest of the workspace (role below viewer)."""
    user = User(email=f"{name}@acme.test", display_name=name.capitalize())
    db.add(user)
    db.flush()
    db.add(WorkspaceMembership(workspace_id=workspace["id"], user_id=user.id, role="guest"))
    db.commit()
    people[name] = _claims(f"{name}@acme.test", name.capitalize())  # the stub reads this dict


def _remove_agent(db, workspace, agent):
    row = db.query(WorkspaceMember).filter_by(workspace_id=workspace["id"], agent_name=agent).one()
    row.status = "removed"
    db.commit()

OADEV_TABLES = {"projects", "project_members", "project_channels", "project_assignments", "project_tasks",
                "doc_registry", "doc_versions", "doc_references", "audit_log", "usage_records",
                "oadev_workflow_definitions", "oadev_workflow_runs", "oadev_workflow_steps", "oadev_turn_holds",
                "oadev_task_decompositions", "oadev_decomposition_items", "oadev_task_verifications",
                "oadev_templates", "oadev_template_expansions", "oadev_execution_envs", "oadev_env_allocations",
                "oadev_skills", "oadev_skill_versions", "oadev_skill_bindings", "oadev_skill_syncs",
                "oadev_machine_principals",
                "oadev_thread_links", "oadev_channel_categories", "oadev_channel_category_links", "oadev_task_requests",
                "oadev_task_channels", "oadev_message_pins", "oadev_org_units"}
FORK_REVISIONS = ("k001_projects", "k002_assignments", "k003_reminders", "k004_tasks", "k005_docs", "k006_audit", "k007_workflows", "k008_routing", "k009_decomposition", "k010_templates_env", "k011_skills", "k012_auth", "k013_ui_contracts", "k014_issues", "k015_plan_dates", "k016_item_after", "k017_project_icon_label", "k018_uncategorized_order", "k019_message_pins", "k020_org_units", "k021_notify_routing")  # stacked in this order after upstream 100


def _list(client, ws, headers):
    return client.get(f"/v1/projects?network={ws['id']}", headers=headers)


def _create(client, ws, headers, name="OpenAgents dev", **extra):
    return client.post("/v1/projects", json={"network": ws["id"], "name": name, **extra}, headers=headers)


def _get(client, ws, headers, pid):
    return client.get(f"/v1/projects/{pid}?network={ws['id']}", headers=headers)


def _patch(client, ws, headers, pid, **body):
    return client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], **body}, headers=headers)


def _add_member(client, ws, headers, pid, kind, ref, role="member"):
    return client.post(f"/v1/projects/{pid}/members",
                       json={"network": ws["id"], "kind": kind, "ref": ref, "role": role}, headers=headers)


def _link(client, ws, headers, pid, channel):
    return client.post(f"/v1/projects/{pid}/channels", json={"network": ws["id"], "channel": channel}, headers=headers)


def _new(client, ws, headers, name="OpenAgents dev", **extra):
    r = _create(client, ws, headers, name, **extra)
    assert r.status_code == 200, r.text
    return r.json()["data"]


class TestCrud:
    def test_create_list_get_patch(self, client, workspace, people):
        p = _new(client, workspace, _bearer("mia", workspace), code_location=r"C:\LLM_WorkSpace\openagents")
        assert p["status"] == "active" and p["code_location"] == r"C:\LLM_WorkSpace\openagents"
        assert p["created_by"] == "human:mia@acme.test"
        # creator is the owner
        assert [(m["kind"], m["email"], m["role"]) for m in p["members"]] == [("human", "mia@acme.test", "owner")]
        assert p["can_edit"] is True

        r = _list(client, workspace, _bearer("vic", workspace))
        assert r.status_code == 200
        [row] = r.json()["data"]["projects"]
        assert row["id"] == p["id"] and row["member_count"] == 1 and row["channel_count"] == 0
        assert row["can_edit"] is False  # viewer, not an owner

        r = _patch(client, workspace, _bearer("mia", workspace), p["id"], name="Renamed", status="archived", code_location="")
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["name"] == "Renamed" and d["status"] == "archived" and d["code_location"] is None
        assert _get(client, workspace, _bearer("vic", workspace), p["id"]).json()["data"]["name"] == "Renamed"

    def test_validation_and_conflicts(self, client, workspace, people):
        h = _bearer("adam", workspace)
        assert _create(client, workspace, h, name="  ").status_code == 400
        _new(client, workspace, h, "A")
        assert _create(client, workspace, h, name="A").status_code == 409
        b = _new(client, workspace, h, "B")
        assert _patch(client, workspace, h, b["id"], name="A").status_code == 409
        assert _patch(client, workspace, h, b["id"], status="nope").status_code == 400
        assert _get(client, workspace, h, "00000000-0000-0000-0000-000000000000").status_code == 404

    def test_project_of_another_workspace_is_not_found(self, client, workspace, people):
        p = _new(client, workspace, _tok(workspace))
        other = client.post("/v1/workspaces", json={"name": "Other", "agent_name": "agent-beta",
                                                    "creator_email": "x@other.test"}).json()["data"]
        r = client.get(f"/v1/projects/{p['id']}?network={other['workspaceId']}",
                       headers={"X-Workspace-Token": other["token"]})
        assert r.status_code == 404


class TestPermissions:
    def test_view_requires_workspace_membership(self, client, workspace, people):
        _new(client, workspace, _tok(workspace))
        # a signed-in stranger (no membership) on a token-protected workspace
        assert _list(client, workspace, {"Authorization": "Bearer nobody"}).status_code in (401, 403)
        assert _list(client, workspace, _bearer("vic", workspace)).status_code == 200

    def test_edit_is_owner_or_admin_or_token(self, client, workspace, people):
        p = _new(client, workspace, _bearer("mia", workspace))
        pid = p["id"]
        # viewer cannot create or edit
        assert _create(client, workspace, _bearer("vic", workspace), name="V").status_code == 403
        assert _patch(client, workspace, _bearer("vic", workspace), pid, name="x").status_code == 403
        # admin can edit without being a member
        assert _patch(client, workspace, _bearer("adam", workspace), pid, code_location="/a").status_code == 200
        # workspace token (agents) can edit
        assert _patch(client, workspace, _tok(workspace), pid, code_location="/b").status_code == 200
        # a plain project member cannot edit; promoting to owner grants it
        assert _add_member(client, workspace, _tok(workspace), pid, "human", "vic@acme.test").status_code == 200
        assert _patch(client, workspace, _bearer("vic", workspace), pid, name="x").status_code == 403
        assert _add_member(client, workspace, _tok(workspace), pid, "human", "vic@acme.test", role="owner").status_code == 200
        assert _patch(client, workspace, _bearer("vic", workspace), pid, name="x").status_code == 200

    def test_agent_identity_creates_and_owns(self, client, workspace, people):
        h = {**_tok(workspace), "X-Agent-Name": "agent-alpha"}
        p = _new(client, workspace, h, "By agent")
        assert p["created_by"] == "openagents:agent-alpha"
        assert [(m["kind"], m["agent_name"], m["role"]) for m in p["members"]] == [("agent", "agent-alpha", "owner")]


class TestMembers:
    def test_add_update_remove(self, client, workspace, people, db):
        h = _tok(workspace)
        p = _new(client, workspace, _bearer("adam", workspace))
        pid = p["id"]
        assert _add_member(client, workspace, h, pid, "agent", "agent-alpha").status_code == 200
        assert _add_member(client, workspace, h, pid, "human", "mia@acme.test").status_code == 200
        # idempotent add, role update
        d = _add_member(client, workspace, h, pid, "human", "mia@acme.test", role="owner").json()["data"]
        assert sorted((m["kind"], m["ref"], m["role"]) for m in d["members"]) == [
            ("agent", "agent-alpha", "member"), ("human", "adam@acme.test", "owner"), ("human", "mia@acme.test", "owner")]
        # by users.id too
        mia_id = next(m["user_id"] for m in d["members"] if m["ref"] == "mia@acme.test")
        r = client.delete(f"/v1/projects/{pid}/members/human/{mia_id}?network={workspace['id']}", headers=h)
        assert r.status_code == 200 and len(r.json()["data"]["members"]) == 2
        r = client.delete(f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}", headers=h)
        assert r.status_code == 200
        assert client.delete(f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}",
                             headers=h).status_code == 404

    def test_last_owner_is_kept(self, client, workspace, people):
        h = _tok(workspace)
        p = _new(client, workspace, _bearer("adam", workspace))
        pid = p["id"]
        assert client.delete(f"/v1/projects/{pid}/members/human/adam@acme.test?network={workspace['id']}",
                             headers=h).status_code == 400
        assert _add_member(client, workspace, h, pid, "human", "adam@acme.test", role="member").status_code == 400

    def test_rejects_outsiders(self, client, workspace, people, db):
        h = _tok(workspace)
        pid = _new(client, workspace, h)["id"]
        assert _add_member(client, workspace, h, pid, "human", "stranger@else.test").status_code == 400
        assert _add_member(client, workspace, h, pid, "agent", "ghost-agent").status_code == 400
        assert _add_member(client, workspace, h, pid, "robot", "x").status_code == 400
        assert _add_member(client, workspace, h, pid, "agent", "agent-alpha", role="boss").status_code == 400
        # an agent of another workspace is rejected
        other = client.post("/v1/workspaces", json={"name": "Other", "agent_name": "agent-beta",
                                                    "creator_email": "x@other.test"}).json()["data"]
        assert db.query(WorkspaceMember).filter_by(workspace_id=other["workspaceId"], agent_name="agent-beta").first()
        assert _add_member(client, workspace, h, pid, "agent", "agent-beta").status_code == 400


class TestChannels:
    def test_link_unlink_and_brief(self, client, workspace, people):
        h = _tok(workspace)
        pid = _new(client, workspace, h)["id"]
        ch = workspace["channel"]["name"]
        # the brief channel must be linked first
        assert _patch(client, workspace, h, pid, brief_channel=ch).status_code == 400
        r = _link(client, workspace, h, pid, ch)
        assert r.status_code == 200, r.text
        assert [c["name"] for c in r.json()["data"]["channels"]] == [ch]
        assert _link(client, workspace, h, pid, ch).status_code == 200  # idempotent
        rb = client.put(f"/v1/channels/{ch}/brief", json={"network": workspace["id"], "objective": "Ship prototype 1"},
                   headers=h)
        assert rb.status_code == 200, rb.text
        d = _patch(client, workspace, h, pid, brief_channel=ch).json()["data"]
        assert d["brief_channel"] == ch and d["brief"]["channel"] == ch
        assert d["brief"]["objective"] == "Ship prototype 1"
        r = client.delete(f"/v1/projects/{pid}/channels/{ch}?network={workspace['id']}", headers=h)
        assert r.status_code == 200
        d = r.json()["data"]
        assert d["channels"] == [] and d["brief_channel"] is None
        assert client.delete(f"/v1/projects/{pid}/channels/{ch}?network={workspace['id']}",
                             headers=h).status_code == 404

    def test_rejects_unknown_and_other_workspace_channels(self, client, workspace, people):
        h = _tok(workspace)
        pid = _new(client, workspace, h)["id"]
        assert _link(client, workspace, h, pid, "no-such-channel").status_code == 400
        other = client.post("/v1/workspaces", json={"name": "Other", "agent_name": "agent-beta",
                                                    "creator_email": "x@other.test"}).json()["data"]
        assert _link(client, workspace, h, pid, other["channel"]["name"]).status_code == 400

    def test_private_channel_is_hidden_from_non_participants(self, client, workspace, people):
        h = _tok(workspace)
        pid = _new(client, workspace, h)["id"]
        _create_thread(client, workspace, name="secret-thread", by="adam", visibility="private")
        assert _link(client, workspace, h, pid, "secret-thread").status_code == 200
        names = lambda who: [c["name"] for c in _get(client, workspace, _bearer(who, workspace), pid).json()["data"]["channels"]]  # noqa: E731
        assert names("adam") == ["secret-thread"]
        assert names("vic") == []
        listed = _list(client, workspace, _bearer("vic", workspace)).json()["data"]["projects"][0]
        assert listed["channel_count"] == 0
        # a non-participant cannot link it either (reads as unknown)
        pid2 = _new(client, workspace, _bearer("mia", workspace), "Mia's")["id"]
        assert _link(client, workspace, _bearer("mia", workspace), pid2, "secret-thread").status_code == 400


# ---------------------------------------------------------------------------
# Review fixes (2026-11-24): M1 guests, M2 malformed ids, L1 removed agents
# ---------------------------------------------------------------------------

class TestReviewFixes:
    def test_guest_cannot_create_or_see_projects(self, client, workspace, people, db):
        _add_guest(db, workspace, people)
        p = _new(client, workspace, _tok(workspace), code_location="/secret/path")
        _add_member(client, workspace, _tok(workspace), p["id"], "human", "mia@acme.test")
        g = _bearer("gus", workspace)
        assert _create(client, workspace, g, name="By guest").status_code == 403
        # no list / detail: code_location and member emails stay hidden
        r = _list(client, workspace, g)
        assert r.status_code == 403 and "/secret/path" not in r.text and "mia@acme.test" not in r.text
        r = _get(client, workspace, g, p["id"])
        assert r.status_code == 403 and "/secret/path" not in r.text
        # viewers still see; members still create
        assert _list(client, workspace, _bearer("vic", workspace)).status_code == 200
        assert _create(client, workspace, _bearer("mia", workspace), name="By member").status_code == 200

    def test_malformed_ids_are_not_found_not_errors(self, client, workspace, people):
        h = _tok(workspace)
        pid = _new(client, workspace, h)["id"]
        ws = workspace["id"]
        assert _get(client, workspace, h, "not-a-uuid").status_code == 404
        assert _patch(client, workspace, h, "not-a-uuid", name="x").status_code == 404
        assert client.delete(f"/v1/projects/not-a-uuid/members/agent/agent-alpha?network={ws}", headers=h).status_code == 404
        assert client.delete(f"/v1/projects/{pid}/members/human/not-a-uuid?network={ws}", headers=h).status_code == 404
        assert _add_member(client, workspace, h, pid, "human", "not-a-uuid").status_code == 400

    def test_removed_agent_cannot_join_or_hold_ownership(self, client, workspace, people, db):
        h = _tok(workspace)
        pid = _new(client, workspace, _bearer("adam", workspace))["id"]
        # an active agent owner, then removed from the workspace
        assert _add_member(client, workspace, h, pid, "agent", "agent-alpha", role="owner").status_code == 200
        _remove_agent(db, workspace, "agent-alpha")
        # cannot be (re)added or promoted
        assert _add_member(client, workspace, h, pid, "agent", "agent-alpha", role="owner").status_code == 400
        # it no longer counts as an owner: adam is the last effective owner
        assert client.delete(f"/v1/projects/{pid}/members/human/adam@acme.test?network={workspace['id']}",
                             headers=h).status_code == 400
        assert _add_member(client, workspace, h, pid, "human", "adam@acme.test", role="member").status_code == 400
        # the stale agent owner itself can still be cleaned up
        r = client.delete(f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}", headers=h)
        assert r.status_code == 200
        assert [(m["kind"], m["ref"], m["role"]) for m in r.json()["data"]["members"]] == [("human", "adam@acme.test", "owner")]


# ---------------------------------------------------------------------------
# Schema: fork tables agree between the ORM and the Alembic revision.
# (The upstream test_migration_schema also compares the init SQL, which is
# stale upstream; see the prototype-1 notes.)
# ---------------------------------------------------------------------------

def _alembic_fork_shape():
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    calls = []
    for rev in FORK_REVISIONS:
        tree = ast.parse((versions / f"{rev}.py").read_text(encoding="utf-8"))
        calls += [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    tables, columns, indexes, uniques = set(), set(), set(), set()
    for call in calls:
        fn = call.func
        name = fn.attr if isinstance(fn, ast.Attribute) else None
        if name == "create_table":
            table = call.args[0].value
            tables.add(table)
            for arg in call.args[1:]:
                if isinstance(arg, ast.Call) and getattr(arg.func, "attr", None) == "Column":
                    columns.add((table, arg.args[0].value))
                if isinstance(arg, ast.Call) and getattr(arg.func, "attr", None) == "UniqueConstraint":
                    uniques.update(k.value.value for k in arg.keywords if k.arg == "name")
        elif name == "add_column":
            table = call.args[0].value
            if len(call.args) > 1 and isinstance(call.args[1], ast.Call):
                columns.add((table, call.args[1].args[0].value))
        elif name == "create_index":
            indexes.add(call.args[0].value)
    return tables, columns, indexes, uniques


def test_fork_tables_match_alembic_revision():
    tables, columns, indexes, uniques = _alembic_fork_shape()
    meta = {t: Base.metadata.tables[t] for t in OADEV_TABLES}
    assert tables == OADEV_TABLES
    assert columns == {(t, c.name) for t, tbl in meta.items() for c in tbl.columns}
    assert indexes == {i.name for tbl in meta.values() for i in tbl.indexes}
    assert uniques == {c.name for tbl in meta.values() for c in tbl.constraints
                       if c.__class__.__name__ == "UniqueConstraint" and c.name}


def test_fork_revision_is_the_single_head_and_deploy_safe():
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    revs, downs = set(), set()
    for path in versions.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                names = {t.id for t in node.targets if isinstance(t, ast.Name)}
                if "revision" in names:
                    revs.add(node.value.value)
                if "down_revision" in names and node.value.value:
                    downs.add(node.value.value)
    assert revs - downs == {FORK_REVISIONS[-1]}
    for rev in FORK_REVISIONS:
        src = (versions / f"{rev}.py").read_text(encoding="utf-8")
        assert "deployment_backward_compatible = True" in src, rev
    k002 = (versions / "k002_assignments.py").read_text(encoding="utf-8")
    assert "down_revision = 'k001_projects'" in k002
    k003 = (versions / "k003_reminders.py").read_text(encoding="utf-8")
    assert "down_revision = 'k002_assignments'" in k003
