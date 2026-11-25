# -*- coding: utf-8 -*-
"""OAdev fork — prototype 5: document registry (versions kept on our side,
expected_version, instruction rights, shared docs, supersede, references and
referrers with `missing`, search through search_docs)."""

from pathlib import Path

from app.oadev.models import Doc, DocReference, DocVersion, ProjectTask

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_reminders import _setup
from tests.test_oadev_tasks import _task


def _doc(client, ws, headers, pid, title="設計メモ", body="本文 v1", kind="reference", **extra):
    return client.post(f"/v1/projects/{pid}/docs",
                       json={"network": ws["id"], "kind": kind, "title": title, "body": body, **extra},
                       headers=headers)


def _shared(client, ws, headers, title="共有の知見", body="共有本文", kind="reference", **extra):
    return client.post("/v1/oadev/docs",
                       json={"network": ws["id"], "kind": kind, "title": title, "body": body, **extra},
                       headers=headers)


def _put(client, ws, headers, ref, expected, **fields):
    return client.put(f"/v1/oadev/docs/{ref}", json={"network": ws["id"], "expected_version": expected, **fields},
                      headers=headers)


def _get(client, ws, headers, ref, query=""):
    return client.get(f"/v1/oadev/docs/{ref}?network={ws['id']}{query}", headers=headers)


def _search(client, ws, headers, query=""):
    r = client.get(f"/v1/oadev/docs?network={ws['id']}{query}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _ref(client, ws, headers, from_kind, from_id, to_doc, **extra):
    return client.post("/v1/oadev/doc-references",
                       json={"network": ws["id"], "from_kind": from_kind, "from_id": from_id, "to_doc": to_doc,
                             **extra}, headers=headers)


def _referrers(client, ws, headers, ref):
    r = client.get(f"/v1/oadev/docs/{ref}/referrers?network={ws['id']}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]["referrers"]


class TestVersions:
    def test_register_update_versions_resolve(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        r = _doc(client, workspace, adam, pid, tags=["design", "p5"], slug="p5-design")
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        doc_id = d["doc"]["id"]
        assert d["doc"]["current_version"] == 1 and d["body"] == "本文 v1" and d["doc"]["is_current"]
        assert d["doc"]["project"]["id"] == pid and d["doc"]["tags"] == ["design", "p5"]

        r = _put(client, workspace, adam, doc_id, 1, body="本文 v2", note="直した")
        assert r.status_code == 200, r.text
        assert r.json()["data"]["doc"]["current_version"] == 2 and r.json()["data"]["changed"] is True

        # identical title and body: no new version
        r = _put(client, workspace, adam, doc_id, 2, body="本文 v2")
        assert r.status_code == 200 and r.json()["data"]["changed"] is False
        assert r.json()["data"]["doc"]["current_version"] == 2

        # a title change is a version too (the title is kept per version)
        r = _put(client, workspace, adam, "p5-design", 2, title="設計メモ（改）")
        assert r.json()["data"]["doc"]["current_version"] == 3

        r = client.get(f"/v1/oadev/docs/{doc_id}/versions?network={workspace['id']}", headers=adam)
        vs = r.json()["data"]["versions"]
        assert [v["version"] for v in vs] == [3, 2, 1] and vs[1]["note"] == "直した"
        assert vs[2]["title"] == "設計メモ" and vs[0]["title"] == "設計メモ（改）"
        r = client.get(f"/v1/oadev/docs/{doc_id}/versions/1?network={workspace['id']}", headers=adam)
        assert r.json()["data"]["body"] == "本文 v1" and r.json()["data"]["is_current_version"] is False
        assert client.get(f"/v1/oadev/docs/{doc_id}/versions/9?network={workspace['id']}",
                          headers=adam).status_code == 404

        # resolve by slug; known_version short-circuits the body
        r = _get(client, workspace, adam, "p5-design")
        assert r.json()["data"]["body"] == "本文 v2" and r.json()["data"]["version"]["version"] == 3
        r = _get(client, workspace, adam, doc_id, "&known_version=3")
        assert r.json()["data"]["unchanged"] is True and "body" not in r.json()["data"]

    def test_expected_version_is_required_and_checked(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        doc_id = _doc(client, workspace, adam, pid).json()["data"]["doc"]["id"]
        r = client.put(f"/v1/oadev/docs/{doc_id}", json={"network": workspace["id"], "body": "x"}, headers=adam)
        assert r.status_code == 422
        assert _put(client, workspace, adam, doc_id, 1, body="b2").status_code == 200
        r = _put(client, workspace, adam, doc_id, 1, body="stale writer")
        assert r.status_code == 409 and r.json()["data"]["current_version"] == 2
        r = _get(client, workspace, adam, doc_id)
        assert r.json()["data"]["body"] == "b2"

    def test_only_the_docs_router_writes_versions(self):
        """Structure (review R2/R4): versions are created only by docs.py (create
        and PUT), and ILIKE search lives only in docsearch.py."""
        app_dir = Path(__file__).resolve().parents[1] / "app"
        writers, likers = {}, set()
        for path in app_dir.rglob("*.py"):
            src = path.read_text(encoding="utf-8")
            if "DocVersion(" in src and "class DocVersion(" not in src:
                writers[path.name] = src.count("DocVersion(")
            if ".ilike(" in src and "oadev" in path.parts:
                likers.add(path.name)
        assert writers == {"docs.py": 2}
        assert likers == {"docsearch.py"}

    def test_validation(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        assert _doc(client, workspace, adam, pid, kind="memo").status_code == 400
        assert _doc(client, workspace, adam, pid, title=" ").status_code == 400
        assert _doc(client, workspace, adam, pid, body="x" * (1024 * 1024 + 1)).status_code == 400
        assert _doc(client, workspace, adam, pid, slug="Bad Slug").status_code == 400
        assert _doc(client, workspace, adam, pid, slug="7f1c2a1e-1111-4222-8333-944455556666").status_code == 400
        assert _doc(client, workspace, adam, pid, slug="dup").status_code == 200
        assert _doc(client, workspace, adam, pid, slug="dup").status_code == 409
        assert _get(client, workspace, adam, "no-such-doc").status_code == 404
        assert _get(client, workspace, adam, "not-a-uuid-or-slug!").status_code == 404


class TestRights:
    def test_reference_doc_edit_right_instruction_owner_action(self, client, workspace, people):
        _join(client, workspace, "bit")
        pid, _, _ = _setup(client, workspace)
        alpha, bit, mia = _agent(workspace), _agent(workspace, "bit"), _bearer("mia", workspace)
        ref = _doc(client, workspace, alpha, pid, title="参考").json()["data"]["doc"]["id"]  # token caller may edit
        assert _put(client, workspace, alpha, ref, 1, body="agent edit").status_code == 200
        assert _doc(client, workspace, mia, pid).status_code == 403  # member, not project owner
        assert _put(client, workspace, mia, ref, 2, body="x").status_code == 403

        # instruction: owner action only (Q2)
        assert _doc(client, workspace, alpha, pid, kind="instruction").status_code == 403
        r = _doc(client, workspace, bit, pid, kind="instruction", title="指示")
        assert r.status_code == 200, r.text
        ins = r.json()["data"]["doc"]["id"]
        assert r.json()["data"]["doc"]["can_edit"] is True
        assert _put(client, workspace, alpha, ins, 1, body="agent rewrite").status_code == 403
        assert _put(client, workspace, _tok(workspace), ins, 1, body="machine").status_code == 403
        assert _put(client, workspace, _bearer("adam", workspace), ins, 1, body="owner").status_code == 200
        # turning a reference into an instruction is an owner action too
        assert _put(client, workspace, alpha, ref, 2, kind="instruction").status_code == 403
        assert _get(client, workspace, alpha, ins).json()["data"]["doc"]["can_edit"] is False

        # archive (logical delete) and supersede: owner actions
        assert client.delete(f"/v1/oadev/docs/{ref}?network={workspace['id']}", headers=alpha).status_code == 403
        r = client.post(f"/v1/oadev/docs/{ref}/supersede", json={"network": workspace["id"], "superseded_by": ins},
                        headers=alpha)
        assert r.status_code == 403
        r = client.delete(f"/v1/oadev/docs/{ref}?network={workspace['id']}", headers=bit)
        assert r.status_code == 200 and r.json()["data"]["doc"]["status"] == "archived"
        # archived: still resolvable by id, out of lists, read-only
        assert _get(client, workspace, alpha, ref).json()["data"]["doc"]["status"] == "archived"
        assert _put(client, workspace, bit, ref, 2, body="x").status_code == 409
        ids = [d["id"] for d in client.get(f"/v1/projects/{pid}/docs?network={workspace['id']}",
                                           headers=alpha).json()["data"]["docs"]]
        assert ref not in ids and ins in ids

    def test_shared_docs(self, client, workspace, people):
        _join(client, workspace, "bit")
        adam, mia, vic = (_bearer(n, workspace) for n in ("adam", "mia", "vic"))
        assert _shared(client, workspace, mia).status_code == 403
        assert _shared(client, workspace, _agent(workspace)).status_code == 403
        assert _shared(client, workspace, _tok(workspace)).status_code == 403
        r = _shared(client, workspace, adam)
        assert r.status_code == 200, r.text
        sid = r.json()["data"]["doc"]["id"]
        assert r.json()["data"]["doc"]["shared"] is True and r.json()["data"]["doc"]["project"] is None
        assert _shared(client, workspace, _agent(workspace, "bit"), title="bit の知見").status_code == 200
        assert _get(client, workspace, mia, sid).status_code == 200
        assert _get(client, workspace, _agent(workspace), sid).status_code == 200
        assert _get(client, workspace, vic, sid).status_code == 404  # viewers: member+ only
        assert _put(client, workspace, mia, sid, 1, body="x").status_code == 403
        assert _put(client, workspace, _agent(workspace, "bit"), sid, 1, body="x").status_code == 200
        assert {d["title"] for d in _search(client, workspace, mia, "&project=none")["docs"]} == {"共有の知見", "bit の知見"}
        assert _search(client, workspace, vic, "&project=none")["docs"] == []


class TestSupersede:
    def test_supersede_resolve_and_search(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        a = _doc(client, workspace, adam, pid, title="旧設計", body="古い方針 alpha").json()["data"]["doc"]["id"]
        b = _doc(client, workspace, adam, pid, title="新設計", body="新しい方針 alpha").json()["data"]["doc"]["id"]
        c = _doc(client, workspace, adam, pid, title="最新設計", body="最新の方針 alpha").json()["data"]["doc"]["id"]
        sup = lambda x, y: client.post(f"/v1/oadev/docs/{x}/supersede",  # noqa: E731
                                       json={"network": workspace["id"], "superseded_by": y}, headers=adam)
        assert sup(a, b).status_code == 200
        assert sup(b, c).status_code == 200
        assert sup(c, a).status_code == 400  # cycle
        assert sup(a, a).status_code == 400  # self
        d = _get(client, workspace, adam, a).json()["data"]["doc"]
        assert d["is_current"] is False and d["superseded_by"]["id"] == b and d["latest"]["id"] == c
        assert d["superseded_by_actor"] == "human:adam@acme.test"

        assert [x["id"] for x in _search(client, workspace, adam, "&q=alpha")["docs"]] == [c]
        got = {x["id"]: x["is_current"] for x in _search(client, workspace, adam, "&q=alpha&include_superseded=true")["docs"]}
        assert got == {a: False, b: False, c: True}
        # the project register lists superseded docs (flagged) by default
        assert len(client.get(f"/v1/projects/{pid}/docs?network={workspace['id']}",
                              headers=adam).json()["data"]["docs"]) == 3
        assert sup(a, None).status_code == 200
        assert _get(client, workspace, adam, a).json()["data"]["doc"]["is_current"] is True


class TestReferences:
    def test_task_reference_referrers_and_cleanup(self, client, workspace, people, db):
        pid, agent_mid, _ = _setup(client, workspace)
        adam, alpha = _bearer("adam", workspace), _agent(workspace)
        doc = _doc(client, workspace, adam, pid, title="指示書", kind="instruction").json()["data"]["doc"]["id"]
        t1 = _task(client, workspace, adam, pid, agent_mid, title="実装する").json()["data"]["task"]["id"]
        t2 = _task(client, workspace, adam, pid, agent_mid, title="試験する").json()["data"]["task"]["id"]

        r = _ref(client, workspace, alpha, "task", t1, doc, pinned_version=1)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["reference"]["from"]["label"] == "実装する"
        assert _ref(client, workspace, alpha, "task", t1, doc).status_code == 409          # duplicate edge
        assert _ref(client, workspace, alpha, "task", t2, doc, pinned_version=5).status_code == 400
        assert _ref(client, workspace, alpha, "task", t2, doc, relation="implements").status_code == 400
        assert _ref(client, workspace, alpha, "issue", t2, doc).status_code == 400
        assert _ref(client, workspace, alpha, "task", "7f1c2a1e-1111-4222-8333-944455556666", doc).status_code == 400
        assert _ref(client, workspace, alpha, "task", t2, doc).status_code == 200
        assert _ref(client, workspace, alpha, "project", pid, doc).status_code == 200
        assert _ref(client, workspace, alpha, "channel", "proj-brief", doc).status_code == 200  # by name
        assert _ref(client, workspace, alpha, "doc", doc, doc).status_code == 400            # self
        assert _ref(client, workspace, _bearer("vic", workspace), "task", t2, doc).status_code == 403

        refs = _referrers(client, workspace, adam, doc)
        assert sorted(x["from_kind"] for x in refs) == ["channel", "project", "task", "task"]
        assert all(x["missing"] is False for x in refs)
        out = client.get(f"/v1/oadev/doc-references?network={workspace['id']}&from_kind=task&from_id={t1}",
                         headers=alpha).json()["data"]["references"]
        assert [(x["to"]["id"], x["pinned_version"], x["to_is_current"]) for x in out] == [(doc, 1, True)]

        # our delete route cleans up; a row vanishing elsewhere shows as missing
        assert client.delete(f"/v1/projects/{pid}/tasks/{t1}?network={workspace['id']}", headers=adam).status_code == 200
        db.delete(db.get(ProjectTask, t2))
        db.commit()
        refs = {x["from_id"]: x for x in _referrers(client, workspace, adam, doc)}
        assert t1 not in refs and refs[t2]["missing"] is True and refs[t2]["from"] is None

        rid = refs[t2]["id"]
        assert client.delete(f"/v1/oadev/doc-references/{rid}?network={workspace['id']}",
                             headers=alpha).status_code == 200
        assert db.get(DocReference, rid) is None

    def test_doc_to_doc_and_archive_drops_outgoing(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        a = _doc(client, workspace, adam, pid, title="A").json()["data"]["doc"]["id"]
        b = _doc(client, workspace, adam, pid, title="B", slug="doc-b").json()["data"]["doc"]["id"]
        assert _ref(client, workspace, adam, "doc", a, "doc-b").status_code == 200
        assert [x["from_id"] for x in _referrers(client, workspace, adam, b)] == [a]
        client.delete(f"/v1/oadev/docs/{a}?network={workspace['id']}", headers=adam)
        assert _referrers(client, workspace, adam, b) == []


class TestSearch:
    def test_substring_over_title_tags_body(self, client, workspace, people):
        pid, _, _ = _setup(client, workspace)
        adam = _bearer("adam", workspace)
        _doc(client, workspace, adam, pid, title="催促の設計", body="停滞したら24時間おきに催促する", tags=["reminder"])
        _doc(client, workspace, adam, pid, title="資料基盤", body="版を積む。100% の保証", tags=["t10"])
        _doc(client, workspace, adam, pid, title="指示", body="手順", kind="instruction")
        hits = _search(client, workspace, adam, "&q=24時間")
        assert [h["title"] for h in hits["docs"]] == ["催促の設計"]
        assert hits["docs"][0]["match"]["fields"] == ["body"] and "24時間" in hits["docs"][0]["match"]["snippet"]
        assert "body" not in hits["docs"][0]
        assert [h["title"] for h in _search(client, workspace, adam, "&q=T10")["docs"]] == ["資料基盤"]
        assert [h["title"] for h in _search(client, workspace, adam, "&q=100%25")["docs"]] == ["資料基盤"]
        assert _search(client, workspace, adam, "&q=%25")["total"] == 1  # % is literal, not a wildcard
        assert [h["title"] for h in _search(client, workspace, adam, "&kind=instruction")["docs"]] == ["指示"]
        assert _search(client, workspace, adam, f"&project={pid}&limit=2")["total"] == 3
        assert len(_search(client, workspace, adam, f"&project={pid}&limit=2")["docs"]) == 2
        # old bodies are not searched: only the current version
        doc = _search(client, workspace, adam, "&q=催促の設計")["docs"][0]
        _put(client, workspace, adam, doc["id"], 1, body="書き換えた")
        assert _search(client, workspace, adam, "&q=24時間")["total"] == 0
