# -*- coding: utf-8 -*-
"""OAdev fork — U10 W1: the metrics' Gantt rows carry what the timeline needs for lineage and progress
(the sub-task's item key, its predecessors, its stage)."""

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan, _verify


def test_gantt_rows_carry_item_key_predecessors_and_stage(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha, bit, adam = _agent(ws), _agent(ws, "bit"), _bearer("adam", ws)
    d = _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "A", "member_id": alpha_mid},
                                                    {"key": "b", "title": "B", "member_id": beta_mid, "after": ["a"]}]
                   ).json()["data"]["decomposition"]
    client.post(f"/v1/oadev/decompositions/{d['id']}/confirm", json={"network": ws["id"]}, headers=bit)
    a = _item(_plan(client, ws, pid, parent), "a")
    _finish(client, ws, alpha, pid, a["task"]["id"])
    _plan(client, ws, pid, parent)
    rows = client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"]}, headers=_tok(ws)).json()["data"]["gantt"]
    by = {r["title"]: r for r in rows}
    assert by["A"]["item_key"] == "a" and by["A"]["stage"] == "awaiting" and by["A"]["parent_id"] == parent
    assert by["B"]["after"] == ["a"] and by["B"]["stage"] == "todo"
    assert by["認証まわりを直す"]["item_key"] is None and by["認証まわりを直す"]["after"] == []
    assert _verify(client, ws, adam, pid, a["task"]["id"], "accepted").status_code == 200
    rows = client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"]}, headers=_tok(ws)).json()["data"]["gantt"]
    assert {r["title"]: r for r in rows}["A"]["stage"] == "verified"


def test_agent_presence_for_the_home_orbs(client, workspace, db, people):
    from app.models import WorkspaceMember
    from tests.test_oadev_reminders import _setup
    from tests.test_oadev_tasks import _task, _tact
    ws = workspace
    _join(client, ws, "agent-beta")
    pid, alpha_mid, _ = _setup(client, ws)
    t = _task(client, ws, _bearer("adam", ws), pid, alpha_mid, title="作業").json()["data"]["task"]["id"]
    for a in ("accept", "start"):
        _tact(client, ws, _agent(ws), pid, t, a)
    db.execute(WorkspaceMember.__table__.update().where(WorkspaceMember.agent_name == "agent-beta").values(status="offline"))
    db.commit()
    r = client.get("/v1/oadev/agent-presence", params={"network": ws["id"]}, headers=_bearer("adam", ws))
    assert r.status_code == 200, r.text
    st = {a["name"]: a["state"] for a in r.json()["data"]["agents"]}
    assert st["agent-alpha"] == "busy" and st["agent-beta"] == "offline"


def _row(tid, status, start=None, end=None, parent=None, stage=None):
    return {"task_id": tid, "parent_id": parent, "status": status, "stage": stage, "planned_start": start, "due_date": end}


def test_project_progress_is_the_duration_weighted_rollup_of_the_top_level():
    """The overview's 進捗 column: same table and formula as the W1 timeline (u10.test.ts has the twin cases: 46 and 25)."""
    from app.oadev.metrics import project_progress
    rows = [
        _row("p", "in_progress"),                                                        # a parent: rolls up its children
        _row("a", "done", "2026-01-01", "2026-01-03", parent="p", stage="awaiting"),     # 3 days × 90
        _row("b", "requested", "2026-01-04", "2026-01-07", parent="p", stage="todo"),    # 4 days × 0
        _row("c", "done", "2026-01-10", "2026-01-10"),                                   # same day = 1 day × 100
        _row("d", "in_progress"),                                                        # undated: excluded, counted
    ]
    p = project_progress(rows)
    # R4: every real task, (3×90 + 4×0 + 1×100) / 8 = 46.25 → 46, not a mean of the parent 39 and c 100
    assert p["pct"] == 46 and p["counted"] == 3 and p["excluded"] == 1
    # nested: a mean of means would give (10 days × 50 + 2 × 0) / 12 = 42; R4 over the real tasks gives 25
    nested = [_row("P", "in_progress"), _row("Q", "in_progress", parent="P"),
              _row("x", "requested", "2026-01-01", "2026-01-02", parent="P", stage="todo"),
              _row("q1", "requested", "2026-01-01", "2026-01-01", parent="Q", stage="todo"),
              _row("q2", "done", "2026-01-10", "2026-01-10", parent="Q", stage="verified")]
    assert project_progress(nested)["pct"] == 25
    assert project_progress([])["pct"] is None
    assert project_progress([_row("x", "declined", "2026-01-01", "2026-01-02")])["pct"] is None


def test_overview_rows_carry_the_progress(client, workspace, db, people):
    from tests.test_oadev_reminders import _setup
    ws = workspace
    _setup(client, ws)
    rows = client.get("/v1/oadev/overview", params={"network": ws["id"]}, headers=_bearer("adam", ws)).json()["data"]["rows"]
    assert rows and all("progress_pct" in r and "progress_excluded" in r for r in rows)
