# -*- coding: utf-8 -*-
"""OAdev fork — U23 (Kie 2026-11-29): people move tasks on the screen.

Case A: accept / start / complete stay the assignee's own; an owner / admin may take a task over (it becomes
theirs and accepted in one step). A person's completion report is kept in the audit trail and posted in the
task's channel, waking nobody."""

from app.oadev.models import AuditLog

from tests.test_visibility import _bearer, _tok, people  # noqa: F401
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _tact, _task


def _detail(client, ws, headers, pid, tid):
    r = client.get(f"/v1/projects/{pid}/tasks/{tid}?network={ws['id']}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _names(d):
    return [a["name"] for a in d["actions"]]


def test_an_admin_takes_an_agents_task_over_and_works_it_like_their_own(client, workspace, people, db):
    pid, agent_mid, mia_mid = _setup(client, workspace)
    adam, mia = _bearer("adam", workspace), _bearer("mia", workspace)
    tid = _task(client, workspace, adam, pid, agent_mid, title="Agent's chore").json()["data"]["task"]["id"]
    assert "take" in _names(_detail(client, workspace, adam, pid, tid))
    assert "take" not in _names(_detail(client, workspace, mia, pid, tid))      # a member who may not manage
    assert _tact(client, workspace, mia, pid, tid, "take").status_code == 403
    assert _tact(client, workspace, _tok(workspace), pid, tid, "take").status_code == 403   # a machine
    r = _tact(client, workspace, adam, pid, tid, "take")
    assert r.status_code == 200, r.text
    t = r.json()["data"]["task"]
    assert t["status"] == "accepted" and t["assignee"]["ref"] == "adam@acme.test" and t["responded_by"]
    d = _detail(client, workspace, adam, pid, tid)
    assert "take" not in _names(d) and "start" in _names(d)                    # now it is adam's own task
    assert _tact(client, workspace, adam, pid, tid, "take").status_code == 409
    assert db.query(AuditLog).filter_by(target_id=tid, action="task.take").count() == 1
    # the agent is no longer the assignee
    assert _tact(client, workspace, {**_tok(workspace), "X-Agent-Name": "agent-alpha"}, pid, tid, "start").status_code == 403
    assert _tact(client, workspace, adam, pid, tid, "start").status_code == 200
    assert _tact(client, workspace, adam, pid, tid, "complete", "Done by hand").status_code == 200


def test_take_is_for_open_tasks_and_members_of_the_project(client, workspace, people):
    pid, agent_mid, mia_mid = _setup(client, workspace)
    adam = _bearer("adam", workspace)
    tid = _task(client, workspace, adam, pid, agent_mid).json()["data"]["task"]["id"]
    agent = {**_tok(workspace), "X-Agent-Name": "agent-alpha"}
    assert _tact(client, workspace, agent, pid, tid, "accept").status_code == 200
    assert _tact(client, workspace, agent, pid, tid, "start").status_code == 200
    assert "take" not in _names(_detail(client, workspace, adam, pid, tid))     # in progress: reassign it instead
    assert _tact(client, workspace, adam, pid, tid, "take").status_code == 409


def test_a_persons_completion_report_is_kept_and_posted_in_the_task_channel(client, workspace, people, db):
    pid, agent_mid, mia_mid = _setup(client, workspace)
    adam, mia = _bearer("adam", workspace), _bearer("mia", workspace)
    tid = _task(client, workspace, adam, pid, mia_mid, title="Check the copy").json()["data"]["task"]["id"]
    for action in ("accept", "start"):
        assert _tact(client, workspace, mia, pid, tid, action).status_code == 200
    r = _tact(client, workspace, mia, pid, tid, "complete", "文言を 3 か所直しました")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["task"]["status"] == "done"
    log = db.query(AuditLog).filter_by(target_id=tid, action="task.complete").one()
    assert log.reason == "文言を 3 か所直しました"
    # where the server posts for this task: its own channel, else the project's notice / brief channel
    from app.oadev.delivery import resolve_channel
    from app.oadev.models import Project, ProjectTask
    ch = resolve_channel(db, db.get(Project, pid), db.get(ProjectTask, tid).channel_id)
    assert ch is not None
    r = client.get(f"/v1/events?network={workspace['id']}&channel={ch.name}&type=workspace.message&limit=50", headers=_tok(workspace))
    evs = r.json()["data"]["events"]
    report = [e for e in evs if "完了報告: 文言を 3 か所直しました" in ((e.get("payload") or {}).get("content") or "")]
    assert len(report) == 1 and report[0]["source"] == "human:mia@acme.test"
    assert report[0]["metadata"]["target_agents"] == ["__no_response__"]          # wakes nobody
    # the assignee alone moves it: adam (admin, not the assignee) cannot complete someone else's task
    t2 = _task(client, workspace, adam, pid, mia_mid, title="Another").json()["data"]["task"]["id"]
    assert _tact(client, workspace, adam, pid, t2, "accept").status_code == 403
