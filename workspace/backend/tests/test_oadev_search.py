# -*- coding: utf-8 -*-
"""OAdev fork — U6: one search over documents and knowledge, with the kind on every hit (B1)."""

from tests.test_visibility import _bearer, no_push, people  # noqa: F401
from tests.test_oadev_docs import _doc, _shared
from tests.test_oadev_reminders import _setup


def _k(client, ws, headers, title, description="", visibility=None, folder=""):
    body = {"network": ws["id"], "title": title, "content": "本文", "description": description}
    if visibility:
        body["visibility"] = visibility
    if folder:
        body["folder_path"] = folder
    r = client.post("/v1/knowledge", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _search(client, ws, headers, q, **params):
    r = client.get("/v1/oadev/search", params={"network": ws["id"], "q": q, **params}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_documents_and_knowledge_in_one_list(client, workspace, people):
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam = _bearer("adam", ws)
    assert _doc(client, ws, adam, pid, title="デプロイ手順 本番").status_code == 200
    assert _shared(client, ws, adam, title="共有 デプロイ規約").status_code == 200
    _k(client, ws, adam, "デプロイで詰まった話", description="ロールバックの経験", visibility="public")
    _k(client, ws, adam, "無関係", description="別件", visibility="public")

    d = _search(client, ws, adam, "デプロイ")
    kinds = [(h["kind"], h["title"]) for h in d["hits"]]
    # documents first; inside a kind, titles that start with the query first
    assert kinds[:2] == [("doc", "デプロイ手順 本番"), ("doc", "共有 デプロイ規約")]
    assert ("knowledge", "デプロイで詰まった話") in kinds and all(t != "無関係" for _, t in kinds)
    assert d["counts"] == {"doc": 2, "knowledge": 1}
    doc_hit = next(h for h in d["hits"] if h["title"] == "デプロイ手順 本番")
    assert doc_hit["project_id"] == pid and doc_hit["shared"] is False
    # description and folder are matched for knowledge; kinds narrows
    assert [h["title"] for h in _search(client, ws, adam, "ロールバック")["hits"]] == ["デプロイで詰まった話"]
    assert {h["kind"] for h in _search(client, ws, adam, "デプロイ", kinds="knowledge")["hits"]} == {"knowledge"}
    # project scope: that project's documents and the shared ones
    scoped = _search(client, ws, adam, "デプロイ", project=pid, kinds="doc")["hits"]
    assert {h["title"] for h in scoped} == {"デプロイ手順 本番", "共有 デプロイ規約"}


def test_private_knowledge_stays_private(client, workspace, people):
    ws = workspace
    _setup(client, ws)
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    _k(client, ws, adam, "秘密の振り返り", visibility="private")
    _k(client, ws, adam, "公開の振り返り", visibility="public")
    mine = {h["title"] for h in _search(client, ws, adam, "振り返り")["hits"]}
    theirs = {h["title"] for h in _search(client, ws, mia, "振り返り")["hits"]}
    assert mine == {"秘密の振り返り", "公開の振り返り"}
    assert theirs == {"公開の振り返り"}                 # the same visibility as GET /v1/knowledge
    listed = {e["title"] for e in client.get(f"/v1/knowledge?network={ws['id']}", headers=mia).json()["data"]["entries"]}
    assert theirs <= listed and "秘密の振り返り" not in listed


def test_bad_queries(client, workspace, people):
    ws = workspace
    _setup(client, ws)
    adam = _bearer("adam", ws)
    q = {"network": ws["id"]}
    assert client.get("/v1/oadev/search", params={**q, "q": "あ"}, headers=adam).status_code == 400
    assert client.get("/v1/oadev/search", params={**q, "q": "ab", "kinds": "tasks"}, headers=adam).status_code == 400
    assert client.get("/v1/oadev/search", params={**q, "q": "ab", "project": "nope"}, headers=adam).status_code == 404


def test_workflow_reads_say_who_may_manage(client, workspace, people):
    """U6: the workflow screens read can_manage from the API (the owner-action rule) instead of judging it."""
    ws = workspace
    pid, _, _ = _setup(client, ws)
    adam, mia = _bearer("adam", ws), _bearer("mia", ws)
    r = client.post(f"/v1/projects/{pid}/workflows", json={"network": ws["id"], "name": "リリース",
                    "steps": [{"key": "impl", "phase": "implementation"}, {"key": "test", "phase": "test", "requires_approval": True}]},
                    headers=adam)
    assert r.status_code == 200, r.text
    q = {"network": ws["id"]}
    for url in (f"/v1/projects/{pid}/workflows", f"/v1/projects/{pid}/workflow-runs"):
        assert client.get(url, params=q, headers=adam).json()["data"]["can_manage"] is True
        assert client.get(url, params=q, headers=mia).json()["data"]["can_manage"] is False
    wid = client.get(f"/v1/projects/{pid}/workflows", params=q, headers=adam).json()["data"]["workflows"][0]["id"]
    assert client.post(f"/v1/oadev/workflows/{wid}/runs", json=q, headers=mia).status_code == 403   # the flag says what the route does
    run = client.post(f"/v1/oadev/workflows/{wid}/runs", json=q, headers=adam).json()["data"]["run"]
    got = client.get(f"/v1/oadev/workflow-runs/{run['id']}", params=q, headers=mia).json()["data"]
    assert got["can_manage"] is False and [s["key"] for s in got["run"]["steps"]] == ["impl", "test"]
