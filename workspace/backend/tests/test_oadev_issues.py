# -*- coding: utf-8 -*-
"""OAdev fork — U3-U4: project repositories, GitHub Issues (read-only) and Issue-linked tasks."""

import pytest

from app.oadev import issues as iss
from app.oadev.models import AuditLog, ProjectTask

from sqlalchemy import func, select

from tests.test_visibility import _bearer, _tok, no_push, people  # noqa: F401
from tests.test_oadev_reminders import _setup


GH = [{"number": 7, "title": "ログインが遅い", "state": "open", "labels": [{"name": "bug"}], "user": {"login": "kie"},
       "created_at": "2026-11-20T00:00:00Z", "updated_at": "2026-11-26T00:00:00Z",
       "html_url": "https://github.com/acme/app/issues/7", "body": "再現手順…"},
      {"number": 8, "title": "PR です", "pull_request": {}, "html_url": "x"}]


@pytest.fixture
def github(monkeypatch):
    """GitHub as a token and a fake REST reply — nothing leaves the test."""
    calls = []
    monkeypatch.setenv("OADEV_GITHUB_TOKEN", "test-token")
    iss._cache.clear()

    def fake_get(path, params):
        calls.append((path, params))
        if path.endswith("/issues"):
            return GH
        return {"title": "番号で取った題名"}
    monkeypatch.setattr(iss, "_get", fake_get)
    yield calls
    iss._cache.clear()


def _repos(client, ws, pid, repos, who="adam"):
    return client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], "repos": repos}, headers=_bearer(who, ws))


def _start(client, ws, pid, mid, number=7, repo="acme/app", who="adam", **extra):
    return client.post(f"/v1/projects/{pid}/issues/start", json={"network": ws["id"], "repo": repo, "number": number,
                       "member_id": mid, "create_channel": False, **extra}, headers=_bearer(who, ws))


def test_repos_and_wip_limits_are_owner_settings(client, workspace, people):
    ws = workspace
    pid, _, _ = _setup(client, ws)
    assert _repos(client, ws, pid, ["acme/app"], who="mia").status_code == 403
    r = _repos(client, ws, pid, ["acme/app", "https://github.com/acme/api", "acme/app"])
    assert r.status_code == 200 and r.json()["data"]["repos"] == ["acme/app", "acme/api"]
    assert _repos(client, ws, pid, ["not a repo"]).status_code == 400
    w = client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], "wip_limits": {"in_progress": 3}}, headers=_bearer("adam", ws))
    assert w.status_code == 200 and w.json()["data"]["wip_limits"] == {"in_progress": 3}
    for bad in ({"done": 1}, {"in_progress": 0}, {"in_progress": "3"}):
        assert client.patch(f"/v1/projects/{pid}", json={"network": ws["id"], "wip_limits": bad},
                            headers=_bearer("adam", ws)).status_code == 400


def test_list_without_token_says_not_connected(client, workspace, db, people, monkeypatch):
    monkeypatch.delenv("OADEV_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    _repos(client, ws, pid, ["acme/app"])
    d = client.get(f"/v1/projects/{pid}/issues?network={ws['id']}", headers=_bearer("adam", ws)).json()["data"]
    assert d["connected"] is False and d["items"] == [] and d["repos"] == ["acme/app"]
    # starting by number still works (the title falls back to repo#number); the list then knows it
    r = _start(client, ws, pid, alpha_mid)
    assert r.status_code == 200 and r.json()["data"]["task"]["title"] == "acme/app#7"
    assert r.json()["data"]["task"]["issue_ref"] == {"repo": "acme/app", "number": 7, "url": "https://github.com/acme/app/issues/7"}
    d = client.get(f"/v1/projects/{pid}/issues?network={ws['id']}", headers=_bearer("adam", ws)).json()["data"]
    assert [(i["number"], i["task"]["status"]) for i in d["items"]] == [(7, "requested")]


def test_list_reads_github_read_only_and_marks_started(client, workspace, db, people, github):
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    _repos(client, ws, pid, ["acme/app"])
    d = client.get(f"/v1/projects/{pid}/issues?network={ws['id']}", headers=_bearer("mia", ws)).json()["data"]
    assert d["connected"] is True and [i["number"] for i in d["items"]] == [7]          # pull requests left out
    assert d["items"][0]["labels"] == ["bug"] and d["items"][0]["task"] is None
    assert all(p.startswith("/repos/acme/app/issues") for p, _ in github)               # reads only
    r = _start(client, ws, pid, alpha_mid)
    assert r.status_code == 200 and r.json()["data"]["task"]["title"] == "ログインが遅い"   # title from the issue
    d = client.get(f"/v1/projects/{pid}/issues?network={ws['id']}", headers=_bearer("mia", ws)).json()["data"]
    assert d["items"][0]["task"]["id"] == r.json()["data"]["task"]["id"]


def test_starting_is_idempotent_and_checked(client, workspace, db, people, github):
    ws = workspace
    pid, alpha_mid, mia_mid = _setup(client, ws)
    _repos(client, ws, pid, ["acme/app"])
    first = _start(client, ws, pid, alpha_mid)
    again = _start(client, ws, pid, mia_mid, title="別の題名")      # another body: still the same issue → the same task
    assert again.status_code == 200 and again.headers.get("X-Idempotent-Replay") == "true"
    assert again.json()["data"]["task"]["id"] == first.json()["data"]["task"]["id"]
    db.expire_all()
    assert db.execute(select(func.count(ProjectTask.id)).where(ProjectTask.issue_number == 7)).scalar_one() == 1
    assert db.execute(select(func.count(AuditLog.id)).where(AuditLog.action == "task.create")).scalar_one() == 1
    assert _start(client, ws, pid, alpha_mid, repo="other/repo").status_code == 400       # not this project's repo
    assert _start(client, ws, pid, alpha_mid, number=0).status_code == 400
    assert client.post(f"/v1/projects/{pid}/issues/start", json={"network": ws["id"], "repo": "acme/app", "number": 9,
                       "member_id": alpha_mid}, headers=_tok(ws)).status_code == 403       # needs a person or an agent


def test_a_racing_start_returns_the_task_that_won(client, workspace, db, people, github, monkeypatch):
    """Two requests pass the 'already started?' check together: the unique index stops the second one."""
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    _repos(client, ws, pid, ["acme/app"])
    won = _start(client, ws, pid, alpha_mid).json()["data"]["task"]["id"]
    real = iss.existing
    seen = {"n": 0}

    def blind(db_, project, repo, number):
        seen["n"] += 1
        return None if seen["n"] == 1 else real(db_, project, repo, number)   # the first look misses the winner
    monkeypatch.setattr(iss, "existing", blind)
    r = _start(client, ws, pid, alpha_mid)
    assert r.status_code == 200 and r.json()["data"]["task"]["id"] == won and r.headers.get("X-Idempotent-Replay") == "true"


def test_link_and_unlink_an_existing_task(client, workspace, db, people, github):
    ws = workspace
    pid, alpha_mid, _ = _setup(client, ws)
    _repos(client, ws, pid, ["acme/app"])
    a = client.post(f"/v1/projects/{pid}/tasks", json={"network": ws["id"], "title": "既存", "member_id": alpha_mid},
                    headers=_bearer("adam", ws)).json()["data"]["task"]["id"]
    b = client.post(f"/v1/projects/{pid}/tasks", json={"network": ws["id"], "title": "既存2", "member_id": alpha_mid},
                    headers=_bearer("adam", ws)).json()["data"]["task"]["id"]
    patch = lambda tid, issue, who="adam": client.patch(f"/v1/projects/{pid}/tasks/{tid}", json={"network": ws["id"], "issue": issue},  # noqa: E731
                                                       headers=_bearer(who, ws))
    assert patch(a, {"repo": "acme/app", "number": 7}, who="mia").status_code == 403
    assert patch(a, {"repo": "acme/app", "number": 7}).json()["data"]["task"]["issue_ref"]["number"] == 7
    assert patch(b, {"repo": "acme/app", "number": 7}).status_code == 409
    assert patch(a, None).json()["data"]["task"]["issue_ref"] is None
    assert patch(b, {"repo": "acme/app", "number": 7}).status_code == 200
