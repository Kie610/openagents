# -*- coding: utf-8 -*-
"""OAdev fork — project assignments (prototype 2): the transition table,
assignee identity (X-Agent-Name), permissions, project/workspace boundaries,
member-removal protection and the one-shot brief-channel notification."""

from app.models import EventRecord, WorkspaceMember

# adam = admin, mia = member, vic = viewer; agent-alpha joined with the workspace.
from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401


def _agent(ws, name="agent-alpha"):
    return {**_tok(ws), "X-Agent-Name": name}


def _project(client, ws, headers, name="OpenAgents dev"):
    r = client.post("/v1/projects", json={"network": ws["id"], "name": name}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _add_member(client, ws, pid, kind, ref, role="member"):
    r = client.post(f"/v1/projects/{pid}/members", json={"network": ws["id"], "kind": kind, "ref": ref, "role": role},
                    headers=_tok(ws))
    assert r.status_code == 200, r.text
    return next(m["id"] for m in r.json()["data"]["members"] if m["ref"] == ref)


def _create(client, ws, headers, pid, phase, member_id, note=None):
    return client.post(f"/v1/projects/{pid}/assignments",
                       json={"network": ws["id"], "phase": phase, "member_id": member_id, "note": note}, headers=headers)


def _act(client, ws, headers, pid, aid, action, reason=None):
    return client.post(f"/v1/projects/{pid}/assignments/{aid}/{action}",
                       json={"network": ws["id"], "reason": reason}, headers=headers)


def _list(client, ws, headers, pid):
    return client.get(f"/v1/projects/{pid}/assignments?network={ws['id']}", headers=headers)


def _one(resp, phase):
    return next(a for a in resp.json()["data"]["assignments"] if a["phase"] == phase)


def _setup(client, ws):
    """A project owned by adam with agent-alpha and mia as members."""
    pid = _project(client, ws, _bearer("adam", ws))["id"]
    agent_mid = _add_member(client, ws, pid, "agent", "agent-alpha")
    mia_mid = _add_member(client, ws, pid, "human", "mia@acme.test")
    return pid, agent_mid, mia_mid


class TestLifecycle:
    def test_agent_accepts_starts_completes(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        r = _create(client, workspace, _bearer("adam", workspace), pid, "design", agent_mid, note="R1/R2")
        assert r.status_code == 200, r.text
        a = _one(r, "design")
        assert a["status"] == "requested" and a["assignee"]["ref"] == "agent-alpha" and a["note"] == "R1/R2"
        assert a["assignee"]["model"] is None  # WorkspaceMember.model null -> UI shows "CLI default"
        aid = a["id"]
        me = _agent(workspace)
        acts = _one(_list(client, workspace, me, pid), "design")["actions"]
        assert acts[:2] == ["accept", "decline"] and "start" not in acts and "complete" not in acts
        # a viewer sees the row but no actions
        assert _one(_list(client, workspace, _bearer("vic", workspace), pid), "design")["actions"] == []
        steps = [("accept", "accepted"), ("start", "in_progress"), ("complete", "done")]
        for action, status in steps:
            r = _act(client, workspace, me, pid, aid, action)
            assert r.status_code == 200, (action, r.text)
            a = _one(r, "design")
            assert a["status"] == status
        assert a["responded_by"] == "openagents:agent-alpha"
        assert a["responded_at"] and a["started_at"] and a["completed_at"] and a["last_transition_at"]

    def test_model_comes_from_workspace_member(self, client, workspace, people, db):
        pid, agent_mid, _ = _setup(client, workspace)
        db.query(WorkspaceMember).filter_by(workspace_id=workspace["id"], agent_name="agent-alpha").one().model = "opus"
        db.commit()
        r = _create(client, workspace, _tok(workspace), pid, "implementation", agent_mid)
        assert _one(r, "implementation")["assignee"]["model"] == "opus"

    def test_human_assignee_by_bearer(self, client, workspace, people):
        pid, _, mia_mid = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "hearing", mia_mid), "hearing")["id"]
        assert _act(client, workspace, _bearer("vic", workspace), pid, aid, "accept").status_code == 403
        r = _act(client, workspace, _bearer("mia", workspace), pid, aid, "accept")
        assert r.status_code == 200 and _one(r, "hearing")["responded_by"] == "human:mia@acme.test"


class TestTransitionTable:
    def test_out_of_order_and_double_actions_are_409(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "test", agent_mid), "test")["id"]
        me = _agent(workspace)
        for action in ("start", "complete"):  # requested -> start/complete skips accept
            assert _act(client, workspace, me, pid, aid, action).status_code == 409
        assert _act(client, workspace, me, pid, aid, "accept").status_code == 200
        assert _act(client, workspace, me, pid, aid, "accept").status_code == 409  # double click
        assert _act(client, workspace, me, pid, aid, "complete").status_code == 409
        assert _act(client, workspace, me, pid, aid, "start").status_code == 200
        assert _act(client, workspace, me, pid, aid, "decline").status_code == 409  # no decline once started
        assert _act(client, workspace, _bearer("adam", workspace), pid, aid, "reopen").status_code == 409  # not done yet
        assert _act(client, workspace, me, pid, aid, "nonsense").status_code == 404

    def test_decline_then_rerequest_then_accept(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "research", agent_mid), "research")["id"]
        me = _agent(workspace)
        r = _act(client, workspace, me, pid, aid, "decline", reason="busy")
        a = _one(r, "research")
        assert a["status"] == "declined" and a["decline_reason"] == "busy"
        # owner action: a plain project member (not owner) is refused
        assert _act(client, workspace, _bearer("mia", workspace), pid, aid, "rerequest").status_code == 403
        r = _act(client, workspace, _bearer("adam", workspace), pid, aid, "rerequest")
        a = _one(r, "research")
        assert a["status"] == "requested" and a["decline_reason"] is None and a["responded_at"] is None
        assert _one(_act(client, workspace, me, pid, aid, "accept"), "research")["status"] == "accepted"

    def test_withdraw_after_accept(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        me = _agent(workspace)
        _act(client, workspace, me, pid, aid, "accept")
        assert _one(_act(client, workspace, me, pid, aid, "decline"), "design")["status"] == "declined"

    def test_reopen_done(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "implementation", agent_mid), "implementation")["id"]
        me = _agent(workspace)
        for action in ("accept", "start", "complete"):
            _act(client, workspace, me, pid, aid, action)
        r = _act(client, workspace, _bearer("adam", workspace), pid, aid, "reopen")
        a = _one(r, "implementation")
        assert a["status"] == "in_progress" and a["completed_at"] is None and a["started_at"]

    def test_reassign_resets_to_requested_even_in_progress(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        me = _agent(workspace)
        _act(client, workspace, me, pid, aid, "accept")
        _act(client, workspace, me, pid, aid, "start")
        r = client.patch(f"/v1/projects/{pid}/assignments/{aid}",
                         json={"network": workspace["id"], "member_id": mia_mid}, headers=_bearer("adam", workspace))
        assert r.status_code == 200, r.text
        a = _one(r, "design")
        assert a["status"] == "requested" and a["assignee"]["ref"] == "mia@acme.test"
        assert a["started_at"] is None and a["responded_at"] is None
        # the old assignee can no longer act
        assert _act(client, workspace, me, pid, aid, "accept").status_code == 403

    def test_done_cannot_be_reassigned_without_reopen(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "test", agent_mid), "test")["id"]
        me = _agent(workspace)
        for action in ("accept", "start", "complete"):
            _act(client, workspace, me, pid, aid, action)
        r = client.patch(f"/v1/projects/{pid}/assignments/{aid}",
                         json={"network": workspace["id"], "member_id": mia_mid}, headers=_bearer("adam", workspace))
        assert r.status_code == 409

    def test_note_edit_does_not_move_last_transition(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        a = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")
        r = client.patch(f"/v1/projects/{pid}/assignments/{a['id']}",
                         json={"network": workspace["id"], "note": "updated"}, headers=_tok(workspace))
        b = _one(r, "design")
        assert b["note"] == "updated" and b["last_transition_at"] == a["last_transition_at"]


class TestIdentityAndPermissions:
    def test_token_without_agent_name_cannot_act_as_assignee(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        r = _act(client, workspace, _tok(workspace), pid, aid, "accept")
        assert r.status_code == 403 and "X-Agent-Name" in r.json()["message"]

    def test_other_agent_and_owner_cannot_act_as_assignee(self, client, workspace, people):
        _join(client, workspace, "agent-beta")
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        assert _act(client, workspace, _agent(workspace, "agent-beta"), pid, aid, "accept").status_code == 403
        assert _act(client, workspace, _bearer("adam", workspace), pid, aid, "accept").status_code == 403  # no proxy

    def test_create_edit_delete_need_edit_rights(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        mia = _bearer("mia", workspace)  # project member, not owner
        assert _create(client, workspace, mia, pid, "design", agent_mid).status_code == 403
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        assert client.patch(f"/v1/projects/{pid}/assignments/{aid}", json={"network": workspace["id"], "note": "x"},
                            headers=mia).status_code == 403
        assert client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={workspace['id']}",
                             headers=mia).status_code == 403
        # viewers can see the table
        assert _list(client, workspace, _bearer("vic", workspace), pid).status_code == 200
        r = client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={workspace['id']}",
                          headers=_bearer("adam", workspace))
        assert r.status_code == 200 and r.json()["data"]["assignments"] == []

    def test_non_member_cannot_view(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        assert _list(client, workspace, {"Authorization": "Bearer nobody"}, pid).status_code in (401, 403)


class TestBoundaries:
    def test_member_of_another_project_is_rejected(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        other = _project(client, workspace, _tok(workspace), "Other")["id"]
        foreign_mid = _add_member(client, workspace, other, "agent", "agent-alpha")
        assert _create(client, workspace, _tok(workspace), pid, "design", foreign_mid).status_code == 400
        assert _create(client, workspace, _tok(workspace), pid, "design", "not-a-uuid").status_code == 400

    def test_phase_vocabulary_and_one_per_phase(self, client, workspace, people):
        pid, agent_mid, mia_mid = _setup(client, workspace)
        assert _create(client, workspace, _tok(workspace), pid, "deploy", agent_mid).status_code == 400
        assert _create(client, workspace, _tok(workspace), pid, "design", agent_mid).status_code == 200
        assert _create(client, workspace, _tok(workspace), pid, "design", mia_mid).status_code == 409

    def test_unknown_and_foreign_project_or_assignment(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        other_ws = client.post("/v1/workspaces", json={"name": "Other", "agent_name": "agent-beta",
                                                      "creator_email": "x@other.test"}).json()["data"]
        oh = {"X-Workspace-Token": other_ws["token"]}
        assert client.get(f"/v1/projects/{pid}/assignments?network={other_ws['workspaceId']}", headers=oh).status_code == 404
        assert client.post(f"/v1/projects/00000000-0000-0000-0000-000000000000/assignments",
                           json={"network": workspace["id"], "phase": "design", "member_id": agent_mid},
                           headers=_tok(workspace)).status_code == 404
        other = _project(client, workspace, _tok(workspace), "Other")["id"]
        assert _act(client, workspace, _agent(workspace), other, aid, "accept").status_code == 404  # wrong project
        assert _act(client, workspace, _agent(workspace), pid, "not-a-uuid", "accept").status_code == 404


class TestMemberRemovalAndNotification:
    def test_member_with_assignment_cannot_be_removed(self, client, workspace, people):
        pid, agent_mid, _ = _setup(client, workspace)
        aid = _one(_create(client, workspace, _tok(workspace), pid, "design", agent_mid), "design")["id"]
        url = f"/v1/projects/{pid}/members/agent/agent-alpha?network={workspace['id']}"
        assert client.delete(url, headers=_tok(workspace)).status_code == 409
        client.delete(f"/v1/projects/{pid}/assignments/{aid}?network={workspace['id']}", headers=_bearer("adam", workspace))
        assert client.delete(url, headers=_tok(workspace)).status_code == 200

    def test_work_channel_gets_one_mention_per_request(self, client, workspace, people, db):
        """N3 (N-a case a): an agent's work instruction without a task channel goes to the project's 作業連絡
        channel (made the first time it is needed), never to the brief or #通知."""
        from app.models import Channel
        from app.oadev.models import Project
        pid, agent_mid, _ = _setup(client, workspace)
        brief = workspace["channel"]["name"]
        h = _tok(workspace)

        def notes(name):
            rows = db.query(EventRecord).filter(EventRecord.target == f"channel/{name}").all()
            return [r for r in rows if (r.metadata_ or {}).get("oadev", {}).get("kind") == "assignment"]

        client.post(f"/v1/projects/{pid}/channels", json={"network": workspace["id"], "channel": brief}, headers=h)
        client.patch(f"/v1/projects/{pid}", json={"network": workspace["id"], "brief_channel": brief}, headers=h)
        aid = _one(_create(client, workspace, h, pid, "design", agent_mid), "design")["id"]
        db.expire_all()
        work = db.get(Channel, db.get(Project, pid).work_channel_id)
        assert work is not None and work.title == "作業連絡"
        posted = notes(work.name)
        assert len(posted) == 1 and notes(brief) == []
        content = posted[0].payload["content"]
        assert "@agent-alpha" in content and "X-Agent-Name: agent-alpha" in content
        # decline + rerequest posts once more, in the same channel
        _act(client, workspace, _agent(workspace), pid, aid, "decline")
        _act(client, workspace, _bearer("adam", workspace), pid, aid, "rerequest")
        db.expire_all()
        assert len(notes(work.name)) == 2
