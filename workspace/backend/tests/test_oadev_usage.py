# -*- coding: utf-8 -*-
"""OAdev fork — prototype 6: token usage ingestion (who may report,
idempotency with duplicate / conflict, channel → project) and the summary
(rights, group_by, tz day buckets, unassigned, range checks)."""

from app.oadev.models import UsageRecord

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_reminders import BRIEF, _setup


def _rec(ext, agent="agent-alpha", when="2026-11-24T16:30:00Z", **kw):
    return {"external_id": ext, "agent_name": agent, "occurred_at": when, "model": "claude-opus-5-5",
            "session_id": "s1", "input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 100,
            "cache_write_tokens": 20, "reasoning_tokens": 2, **kw}


def _post(client, ws, headers, records, source="claude-code", reporter="usage-collector"):
    body = {"network": ws["id"], "source": source, "records": records}
    if reporter:
        body["reporter"] = reporter
    return client.post("/v1/oadev/usage", json=body, headers=headers)


def _summary(client, ws, headers, query):
    return client.get(f"/v1/oadev/usage/summary?network={ws['id']}{query}", headers=headers)


class TestIngest:
    def test_who_may_report(self, client, workspace, people):
        tok = _tok(workspace)
        assert _post(client, workspace, tok, [_rec("a")]).status_code == 200            # collector
        assert _post(client, workspace, tok, [_rec("b")], reporter=None).status_code == 403
        assert _post(client, workspace, tok, [_rec("b")], reporter="someone").status_code == 403
        assert _post(client, workspace, _bearer("adam", workspace), [_rec("b")]).status_code == 403
        r = _post(client, workspace, _agent(workspace), [_rec("c"), _rec("d", agent="bit")], reporter=None)
        assert r.status_code == 200
        d = r.json()["data"]
        assert d["inserted"] == 1 and d["rejected"][0]["external_id"] == "d"
        assert d["reported_by"] == "openagents:agent-alpha"
        assert _post(client, workspace, tok, [_rec("e")], source="Bad Source").status_code == 400

    def test_idempotent_duplicate_and_conflict(self, client, workspace, db, people):
        tok = _tok(workspace)
        d = _post(client, workspace, tok, [_rec("m1"), _rec("m2"), _rec("m1")]).json()["data"]
        assert (d["inserted"], d["duplicate"], d["conflict"]) == (2, 1, 0)       # in-batch repeat
        d = _post(client, workspace, tok, [_rec("m1"), _rec("m2", output_tokens=999)]).json()["data"]
        assert (d["inserted"], d["duplicate"], d["conflict"]) == (0, 1, 1) and d["conflicts"] == ["m2"]
        row = db.query(UsageRecord).filter_by(external_id="m2").one()
        assert row.output_tokens == 5 and row.reported_by == "collector:usage-collector"  # first value kept
        # the same key under another source is a different record
        assert _post(client, workspace, tok, [_rec("m1")], source="codex").json()["data"]["inserted"] == 1

    def test_channel_resolves_to_project(self, client, workspace, db, people):
        pid, _, _ = _setup(client, workspace)
        tok = _tok(workspace)
        _post(client, workspace, tok, [_rec("p1", channel=BRIEF), _rec("p2", channel="no-such"), _rec("p3")])
        rows = {r.external_id: r for r in db.query(UsageRecord).all()}
        assert rows["p1"].project_id == pid and rows["p1"].channel_id
        assert rows["p2"].project_id is None and rows["p2"].channel_id is None
        assert rows["p3"].project_id is None


class TestSummary:
    def test_groups_tz_and_unassigned(self, client, workspace, people):
        _join(client, workspace, "bit")
        pid, _, _ = _setup(client, workspace)
        tok, adam = _tok(workspace), _bearer("adam", workspace)
        _post(client, workspace, tok, [
            _rec("x1", channel=BRIEF, when="2026-11-24T16:30:00Z"),                     # JST 11-25
            _rec("x2", channel=BRIEF, when="2026-11-24T14:00:00Z"),                     # JST 11-24
            _rec("x3", agent="bit", when="2026-11-25T01:00:00Z", model="gpt-6.2-sol"),  # unassigned
        ])
        q = "&from=2026-11-20&to=2026-12-01"
        assert _summary(client, workspace, _bearer("mia", workspace), q).status_code == 403
        assert _summary(client, workspace, _agent(workspace), q).status_code == 403
        assert _summary(client, workspace, tok, q).status_code == 403
        assert _summary(client, workspace, _agent(workspace, "bit"), q).status_code == 200

        d = _summary(client, workspace, adam, q + "&group_by=agent,day&tz=Asia/Tokyo").json()["data"]
        got = {(g["agent"], g["day"]): g["records"] for g in d["groups"]}
        assert got == {("agent-alpha", "2026-11-24"): 1, ("agent-alpha", "2026-11-25"): 1, ("bit", "2026-11-25"): 1}
        utc = _summary(client, workspace, adam, q + "&group_by=day").json()["data"]
        assert {g["day"]: g["records"] for g in utc["groups"]} == {"2026-11-24": 2, "2026-11-25": 1}
        assert d["total"]["records"] == 3 and d["total"]["cache_read_tokens"] == 300
        assert d["unassigned"]["records"] == 1

        p = _summary(client, workspace, adam, q + "&group_by=project,model").json()["data"]
        by = {((g["project"] or {}).get("name"), g["model"]): g["input_tokens"] for g in p["groups"]}
        assert by == {("OpenAgents dev", "claude-opus-5-5"): 20, (None, "gpt-6.2-sol"): 10}
        assert _summary(client, workspace, adam, q + "&project=none").json()["data"]["total"]["records"] == 1
        assert _summary(client, workspace, adam, q + f"&project={pid}&agent=agent-alpha").json()["data"]["total"]["records"] == 2

    def test_range_and_parameter_checks(self, client, workspace, people):
        adam = _bearer("adam", workspace)
        assert _summary(client, workspace, adam, "").status_code == 400
        assert _summary(client, workspace, adam, "&from=2026-01-01&to=2026-06-01").status_code == 400  # > 93 days
        assert _summary(client, workspace, adam, "&from=2026-11-25&to=2026-11-24").status_code == 400
        assert _summary(client, workspace, adam, "&from=2026-11-01&to=2026-11-30&group_by=week").status_code == 400
        assert _summary(client, workspace, adam, "&from=2026-11-01&to=2026-11-30&tz=Mars/Base").status_code == 400
        r = _summary(client, workspace, adam, "&from=2026-11-01&to=2026-11-30&tz=%2B09:00")
        assert r.status_code == 200 and r.json()["data"]["unassigned"]["records"] == 0
