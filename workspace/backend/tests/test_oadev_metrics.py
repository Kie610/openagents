# -*- coding: utf-8 -*-
"""OAdev fork — U5: planned dates (k015), project metrics and the cross-project overview."""

from datetime import date, datetime, timedelta, timezone

from app.oadev import metrics as mx
from app.oadev.models import ProjectTask, UsageRecord

from tests.test_visibility import _bearer, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_decomposition import _decompose, _finish, _item, _parent, _plan
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task, _tact


def _metrics(client, ws, pid, who="adam", **q):
    r = client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"], **q}, headers=_bearer(who, ws))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_percentile_and_state_rebuild():
    assert mx.percentile([], 50) is None
    assert mx.percentile([1, 2, 3, 4], 50) == 2 and mx.percentile([1, 2, 3, 4], 85) == 4
    t0 = datetime(2026, 11, 20, 9, tzinfo=timezone.utc)
    t = ProjectTask(status="done", requested_at=t0, responded_at=t0 + timedelta(days=1),
                    started_at=t0 + timedelta(days=2), completed_at=t0 + timedelta(days=4))
    end = lambda d: datetime(2026, 11, d, 23, 59, tzinfo=timezone.utc)  # noqa: E731
    assert [mx.state_on(t, end(d)) for d in (19, 20, 21, 22, 23, 24)] == [None, "requested", "accepted", "in_progress",
                                                                          "in_progress", "done"]


def test_planned_dates_on_tasks(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    t = _task(client, ws, adam, pid, alpha_mid, title="計画あり", planned_start="2026-12-01", due_date="2026-12-05").json()["data"]["task"]
    assert (t["planned_start"], t["due_date"]) == ("2026-12-01", "2026-12-05")
    assert _task(client, ws, adam, pid, alpha_mid, title="逆", planned_start="2026-12-05", due_date="2026-12-01").status_code == 400
    assert _task(client, ws, adam, pid, alpha_mid, title="壊れた", due_date="12/05").status_code == 400
    url = f"/v1/projects/{pid}/tasks/{t['id']}"
    assert client.patch(url, json={"network": ws["id"], "due_date": "2026-12-09"}, headers=_agent(ws)).json()["data"]["task"]["due_date"] == "2026-12-09"
    assert client.patch(url, json={"network": ws["id"], "due_date": "2026-11-01"}, headers=adam).status_code == 400   # before start
    assert client.patch(url, json={"network": ws["id"], "due_date": "2026-12-09"}, headers=_bearer("mia", ws)).status_code == 403
    cleared = client.patch(url, json={"network": ws["id"], "planned_start": "", "due_date": None}, headers=adam).json()["data"]["task"]
    assert (cleared["planned_start"], cleared["due_date"]) == (None, None)


def test_metrics_from_real_times(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam, alpha = _bearer("adam", ws), _agent(ws)
    now = datetime.now(timezone.utc)
    ids = [_task(client, ws, adam, pid, alpha_mid, title=f"t{i}").json()["data"]["task"]["id"] for i in range(4)]
    for a in ("accept", "start", "complete"):
        _tact(client, ws, alpha, pid, ids[0], a)
    for a in ("accept", "start"):
        _tact(client, ws, alpha, pid, ids[1], a)
    _tact(client, ws, alpha, pid, ids[2], "accept")
    _tact(client, ws, alpha, pid, ids[3], "decline", reason="できない")
    # put real-looking times on the finished one: started 3 days ago, done yesterday (48h)
    done = db.get(ProjectTask, ids[0])
    done.requested_at = done.responded_at = now - timedelta(days=4)
    done.started_at, done.completed_at = now - timedelta(days=3), now - timedelta(days=1)
    late = db.get(ProjectTask, ids[1])
    late.due_date = date.today() - timedelta(days=1)
    db.add(UsageRecord(workspace_id=ws["id"], project_id=pid, agent_name="agent-alpha", source="claude-code", external_id="m-1",
                       input_tokens=300, output_tokens=50, reported_cost_usd=0.2, occurred_at=now, reported_by="t"))
    db.commit()

    m = _metrics(client, ws, pid, range="14d")
    assert m["now"]["wip"] == {"requested": 0, "accepted": 1, "in_progress": 1}
    assert len(m["cfd"]) == 14 and m["cfd"][-1] == {"date": date.today().isoformat(), "requested": 0, "accepted": 1,
                                                     "in_progress": 1, "done": 1}
    assert m["cfd"][-5]["done"] == 0 and m["cfd"][-2]["done"] == 1                   # rebuilt from the times
    assert m["burndown"][-1]["remaining"] == 2 and sum(d["done"] for d in m["throughput"]) == 1
    assert m["cycle"]["median"] == 48.0 and m["cycle"]["points"][0]["task_id"] == ids[0]
    assert m["load"] == [{"assignee": "agent-alpha", "requested": 0, "accepted": 1, "in_progress": 1}]
    assert m["cost"][-1]["input_tokens"] == 300 and m["cost_reported_usd"] == 0.2
    g = {x["task_id"]: x for x in m["gantt"]}
    assert ids[3] not in g and g[ids[1]]["overdue"] is True and g[ids[0]]["overdue"] is False
    assert client.get(f"/v1/projects/{pid}/metrics", params={"network": ws["id"], "range": "7y"},
                      headers=_bearer("adam", ws)).status_code == 400


def test_waits_and_overview_share_one_source(client, workspace, db, people):
    ws = workspace
    pid, parent, alpha_mid, beta_mid, _ = _parent(client, ws, db)
    alpha = _agent(ws)
    _tact(client, ws, alpha, pid, parent, "start")
    assert _decompose(client, ws, alpha, pid, parent, [{"key": "a", "title": "下調べ", "member_id": alpha_mid}]).status_code == 200
    child = _item(_plan(client, ws, pid, parent), "a")["task"]["id"]
    _finish(client, ws, alpha, pid, child, start_from="accepted")
    _plan(client, ws, pid, parent)        # the lazy sync marks the item submitted
    m = _metrics(client, ws, pid)
    assert [w["kind"] for w in m["now"]["waits"]["items"]] == ["verification"]
    assert m["now"]["waits"]["items"][0]["task_id"] == child
    rows = client.get("/v1/oadev/overview", params={"network": ws["id"]}, headers=_bearer("mia", ws)).json()["data"]["rows"]
    row = next(r for r in rows if r["project_id"] == pid)
    assert row == mx.overview_row(type("P", (), {"id": pid, "name": row["name"]}), m)     # the same numbers as the metrics
    assert row["waits"] == 1 and row["open"] == sum(m["now"]["wip"].values())


def test_task_detail_says_who_may_edit_dates(client, workspace, db, people):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    adam = _bearer("adam", ws)
    tid = _task(client, ws, adam, pid, alpha_mid, title="編集権").json()["data"]["task"]["id"]
    url, q = f"/v1/projects/{pid}/tasks/{tid}", {"network": ws["id"]}
    can = lambda h: client.get(url, params=q, headers=h).json()["data"]["can_edit"]  # noqa: E731
    assert can(adam) is True and can(_agent(ws)) is True and can(_bearer("mia", ws)) is False
    # the flag says what PATCH accepts
    assert client.patch(url, json={**q, "planned_start": "2026-12-01"}, headers=_bearer("mia", ws)).status_code == 403
    assert client.patch(url, json={**q, "planned_start": "2026-12-01"}, headers=_agent(ws)).status_code == 200
