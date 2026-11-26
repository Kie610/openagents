# -*- coding: utf-8 -*-
"""OAdev fork — prototype 11: skills. The manifest builder (ops/oadev/skills)
on a repository shaped like Kie610/ai-agent-skills, push sync (versions,
idempotence, archive / restore / held, guards, secrets), the index and the
lazy body read, the phases / roles overlay, bindings and for-context, export."""

import importlib.util
import os
import sqlite3
import tempfile

import pytest
from sqlalchemy import func, select

from app.oadev.models import OadevSkill, OadevSkillVersion

from tests.test_visibility import _bearer, _join, _tok, no_push, people  # noqa: F401
from tests.test_oadev_assignments import _agent
from tests.test_oadev_audit import SKILL_EXPECTED
from tests.test_oadev_reminders import _setup

_BUILDER = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "operations", "oadev", "skills",
                                         "build_manifest.py"))


def _builder():
    if not os.path.isfile(_BUILDER):
        pytest.skip("operations/oadev/skills is not in this checkout")
    spec = importlib.util.spec_from_file_location("oadev_build_manifest", _BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _w(root, rel, text, mode="w"):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": ""})) as f:
        f.write(text)


def _skill(root, folder, name, desc, extra=""):
    _w(root, f"{folder}/SKILL.md", f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n手順。{extra}\n")


COMMON = """# 共通

## スキルマップ

`S` = `D:/GitHub/x/ai-agent-skills/skills`、`V` = `D:/GitHub/x/ai-agent-skills/vendor`、`P` = `D:/GitHub/x/ai-agent-skills/pstack`、`A` = `C:/Users/x/.agents/skills`

| 条件 | 読むパス |
|---|---|
| 開発handoffを作る・再開する | `S/agent-handoff/SKILL.md` |
| KiCad で回路図や基板を扱う | `S/kicad-schematic/SKILL.md`、`S/kicad-pcb/SKILL.md` |
| 日本語の文章を直す | `V/yomiyasu/SKILL.md` |
| 設計・レビュー・テストの原則 | `P/MAP.md` |
| 退役した手順 | `archive/old/SKILL.md` |
| 外の手順 | `A/elsewhere/SKILL.md`、`C:/Users/x/.codex/skills/parts/SKILL.md` |

## 次の節

| 条件 | 読むパス |
|---|---|
| ここは地図ではない | `S/unmapped/SKILL.md` |
"""

PMAP = """# pstack の副マップ

`P` = この副マップのあるフォルダ、`PB` = `P/poteto-mode/playbooks`

- 最初に `P/poteto-mode/SKILL.md` を読む。
- 個別のスキルの表は [INDEX.md](INDEX.md) にある。

| 条件 | 読むパス |
|---|---|
| 設計の筋を通す | `architect/SKILL.md` |
| 回路図にも効く | `S/kicad-schematic/SKILL.md` |
| 理由を問う | `/why`、`deslop` |
| 不具合を直す | `PB/bug-fix.md` |
| 謎の名前 | `nosuchskill` |
"""


@pytest.fixture
def repo():
    root = tempfile.mkdtemp(prefix="skills-repo-")
    _w(root, "global/common.md", COMMON)
    _w(root, "pstack/MAP.md", PMAP)
    _skill(root, "skills/agent-handoff", "agent-handoff", "開発handoffの作成・再開・更新・検証に使う。")
    _w(root, "skills/agent-handoff/references/guide.md", "参照\n")
    _skill(root, "skills/kicad-schematic", "kicad-schematic", "KiCad の回路図")
    _skill(root, "skills/kicad-pcb", "kicad-pcb", "KiCad の基板")
    _skill(root, "skills/unmapped", "unmapped", "地図にない")
    _skill(root, "vendor/yomiyasu", "yomiyasu", "読みやすさの検査")
    _w(root, "vendor/yomiyasu/scripts/yomiyasu_diff.py", "# big\n" + "x = 1  # 読み\n" * 30000)   # > 256KB
    _w(root, "vendor/yomiyasu/assets/logo.png", b"\x89PNG\r\n\x1a\n\0\0binary", "wb")
    _skill(root, "pstack/architect", "architect", "設計")
    _skill(root, "pstack/tdd", "tdd", "テスト駆動")
    _skill(root, "pstack/why", "why", "理由を問う")
    _skill(root, "pstack/deslop", "deslop", "整える")
    _w(root, "pstack/poteto-mode/playbooks/bug-fix.md", "# bug fix\n")
    _skill(root, "pstack/poteto-mode", "poteto-mode", "進め方")
    _w(root, "pstack/INDEX.md", "| 条件 | 読むパス |\n|---|---|\n| テストから書く | `P/tdd/SKILL.md` |\n")
    _skill(root, "plugins/ponytail-ja/skills/ponytail", "ponytail", "ponytail")
    _skill(root, "plugins/ponytail-ja/.openclaw/skills/ponytail", "ponytail", "ponytail")
    _skill(root, "archive/old", "old", "退役")
    _skill(root, "docs/plans/x/skill-snapshot", "snapshot", "資料内")
    return root


def _manifest(repo):
    m, report = _builder().build(repo, commit="c4f1e7a", source_repo="Kie610/ai-agent-skills")
    return m, report


def _sync(client, ws, headers, manifest, **extra):
    return client.post("/v1/oadev/skills/sync", json={"network": ws["id"], **manifest, **extra}, headers=headers)


def _by_path(client, ws, headers, **q):
    params = "&".join(f"{k}={v}" for k, v in {"network": ws["id"], "on_map": "all", **q}.items())
    rows = client.get(f"/v1/oadev/skills?{params}", headers=headers).json()["data"]["skills"]
    return {s["source_path"]: s for s in rows}


class TestBuilder:
    def test_manifest_follows_the_map(self, repo):
        m, r = _manifest(repo)
        paths = {s["source_path"]: s for s in m["skills"]}
        assert r["skill_md_found"] == 14 and r["excluded"] == 2 and r["in_manifest"] == 12
        assert "archive/old" not in paths and not any(p.startswith("docs/") for p in paths)
        assert r["on_map"] == 9 and r["maps_read"] == ["global/common.md", "pstack/MAP.md", "pstack/INDEX.md"]
        assert {p for p, s in paths.items() if s["on_map"]} == {
            "skills/agent-handoff", "skills/kicad-schematic", "skills/kicad-pcb", "vendor/yomiyasu",
            "pstack/architect", "pstack/tdd", "pstack/why", "pstack/deslop", "pstack/poteto-mode"}
        assert r["on_map_from_text_only"] == ["pstack/poteto-mode"]
        assert paths["pstack/poteto-mode"]["when"] == ["最初に P/poteto-mode/SKILL.md を読む。"]
        assert paths["pstack/why"]["when"] == ["理由を問う"]                 # bare names and /name resolve
        assert r["unresolved"] == {"outside_repo": ["A/elsewhere/SKILL.md", "C:/Users/x/.codex/skills/parts/SKILL.md"],
                                   "not_a_skill": ["PB/bug-fix.md"], "unmatched_name": ["nosuchskill"]}
        assert r["prefixes"]["PB"] == "P/poteto-mode/playbooks"              # defined in the sub-map, chained
        assert r["prefixes"]["A"].startswith("!outside:") and r["prefixes"]["S"] == "skills"
        assert r["off_map"] == sorted(["skills/unmapped", "plugins/ponytail-ja/skills/ponytail",
                                       "plugins/ponytail-ja/.openclaw/skills/ponytail"])
        assert paths["skills/unmapped"]["on_map"] is False          # only the スキルマップ section counts
        assert paths["skills/kicad-pcb"]["when"] == ["KiCad で回路図や基板を扱う"]
        assert paths["skills/kicad-schematic"]["when"] == ["KiCad で回路図や基板を扱う", "回路図にも効く"]
        assert paths["pstack/tdd"]["when"] == ["テストから書く"]
        y = {f["path"]: f for f in paths["vendor/yomiyasu"]["files"]}
        assert "text" not in y["scripts/yomiyasu_diff.py"] and y["scripts/yomiyasu_diff.py"]["size"] > 256 * 1024
        assert "text" not in y["assets/logo.png"]
        assert r["files_path_sha_only"] == ["vendor/yomiyasu/assets/logo.png", "vendor/yomiyasu/scripts/yomiyasu_diff.py"]
        assert paths["skills/agent-handoff"]["description"].startswith("開発handoff")
        assert r["on_map_excluded_roots"] == ["archive/old"]
        assert r["prefixes"]["S"] == "skills"

    def test_content_hash_is_the_servers(self, repo):
        from app.oadev.skills import content_hash as server_hash, sha256_text
        m, _ = _manifest(repo)
        for s in m["skills"]:
            assert s["content_sha256"] == server_hash(sha256_text(s["body"]), s["files"])


class TestSync:
    def test_push_sync_is_idempotent_and_versions_bodies(self, client, workspace, db, people, repo):
        _join(client, workspace, "bit")
        bit, alpha = _agent(workspace, "bit"), _agent(workspace)
        m, _ = _manifest(repo)
        assert _sync(client, workspace, _bearer("mia", workspace), m).status_code == 403
        assert _sync(client, workspace, alpha, m).status_code == 403
        assert _sync(client, workspace, _tok(workspace), m).status_code == 403
        assert _sync(client, workspace, bit, {**m, "skills": []}).status_code == 400
        r = _sync(client, workspace, bit, m)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["sync"]["counts"]["added"] == 12
        again = _sync(client, workspace, bit, m).json()["data"]["sync"]
        assert again["counts"]["unchanged"] == 12 and again["details"] == []
        assert sum(v for k, v in again["counts"].items() if k != "unchanged") == 0
        # the index: on_map by default, ponytail twice (unique by path), archive / docs never
        default = client.get(f"/v1/oadev/skills?network={workspace['id']}", headers=alpha).json()["data"]
        assert default["total"] == 9
        allp = _by_path(client, workspace, alpha)
        assert len(allp) == 12 and [s["name"] for s in allp.values()].count("ponytail") == 2
        assert "body" not in allp["skills/agent-handoff"]                    # the index never carries bodies
        # keyword match in Python over name / description / tags / when (Q2)
        hits = client.get(f"/v1/oadev/skills?network={workspace['id']}&q=kicad の回路図", headers=alpha).json()["data"]["skills"]
        assert [s["source_path"] for s in hits] == ["skills/kicad-schematic"]
        hits = client.get(f"/v1/oadev/skills?network={workspace['id']}&q=テストから", headers=alpha).json()["data"]["skills"]
        assert [s["source_path"] for s in hits] == ["pstack/tdd"]                # matched on `when`
        # the lazy read
        y = allp["vendor/yomiyasu"]
        b = client.get(f"/v1/oadev/skills/{y['id']}/body?network={workspace['id']}", headers=alpha).json()["data"]
        assert b["body"].startswith("---\nname: yomiyasu") and b["source_commit"] == "c4f1e7a" and b["version"] == 1
        big = client.get(f"/v1/oadev/skills/{y['id']}/body?network={workspace['id']}&file=scripts/yomiyasu_diff.py", headers=alpha)
        assert big.status_code == 404 and "vendor/yomiyasu/scripts/yomiyasu_diff.py" in big.json()["message"]
        h = allp["skills/agent-handoff"]
        f = client.get(f"/v1/oadev/skills/{h['id']}/body?network={workspace['id']}&file=references/guide.md", headers=alpha)
        assert f.json()["data"]["text"] == "参照\n"
        # a change → v2; the old version stays readable
        _w(repo, "skills/agent-handoff/SKILL.md", "---\nname: agent-handoff\ndescription: 更新\n---\n新しい手順\n")
        m2, _ = _manifest(repo)
        c = _sync(client, workspace, bit, m2).json()["data"]["sync"]["counts"]
        assert c["changed"] == 1 and c["unchanged"] == 11
        assert client.get(f"/v1/oadev/skills/{h['id']}/body?network={workspace['id']}&version=1",
                          headers=alpha).json()["data"]["body"].startswith("---\nname: agent-handoff\ndescription: 開発")
        assert client.get(f"/v1/oadev/skills/{h['id']}?network={workspace['id']}", headers=alpha).json()["data"]["skill"]["description"] == "更新"
        assert db.execute(select(func.count(OadevSkillVersion.id))).scalar_one() == 13
        # the map changes, not the content → reindexed, no new version
        _w(repo, "global/common.md", COMMON.replace("`V/yomiyasu/SKILL.md`", "`S/unmapped/SKILL.md`、`V/yomiyasu/SKILL.md`"))
        c = _sync(client, workspace, bit, _manifest(repo)[0]).json()["data"]["sync"]["counts"]
        assert c["reindexed"] == 1 and db.execute(select(func.count(OadevSkillVersion.id))).scalar_one() == 13

    def test_archive_restore_held_guards_and_secrets(self, client, workspace, db, people, repo):
        _join(client, workspace, "bit")
        bit, adam = _agent(workspace, "bit"), _bearer("adam", workspace)
        m, _ = _manifest(repo)
        _sync(client, workspace, bit, m)
        paths = _by_path(client, workspace, bit)
        # gone from the manifest → archived (never deleted); back → restored with its history
        less = {**m, "skills": [s for s in m["skills"] if s["source_path"] != "skills/unmapped"]}
        assert _sync(client, workspace, bit, less).json()["data"]["sync"]["counts"]["archived"] == 1
        assert db.get(OadevSkill, paths["skills/unmapped"]["id"]).status == "archived"
        assert _sync(client, workspace, bit, m).json()["data"]["sync"]["counts"]["restored"] == 1
        # archived by hand is sticky
        assert client.delete(f"/v1/oadev/skills/{paths['skills/unmapped']['id']}?network={workspace['id']}",
                             headers=adam).status_code == 200
        assert _sync(client, workspace, bit, m).json()["data"]["sync"]["counts"]["held"] == 1
        # archiving more than half needs the explicit flag
        few = {**m, "skills": m["skills"][:2]}
        assert _sync(client, workspace, bit, few).status_code == 409
        assert _sync(client, workspace, bit, few, confirm_mass_archive=True).status_code == 200
        _sync(client, workspace, bit, m, confirm_mass_archive=True)
        # a secret rejects that one skill only; it keeps its last good version and is not archived
        bad = [dict(s) for s in m["skills"]]
        i = next(n for n, s in enumerate(bad) if s["source_path"] == "skills/kicad-pcb")
        bad[i]["body"] = bad[i]["body"] + "\napi_key = AKIAABCDEFGHIJKLMNOP1234\n"
        bad[i]["content_sha256"] = None
        r = _sync(client, workspace, bit, {**m, "skills": bad}).json()["data"]["sync"]
        assert r["counts"]["rejected"] == 1 and r["counts"]["archived"] == 0
        assert [d["reason"] for d in r["details"] if d["result"] == "rejected"] == ["SKILL.md looks like it holds a secret"]
        assert db.get(OadevSkill, paths["skills/kicad-pcb"]["id"]).status == "active"
        # placeholders and long runs in scripts are not secrets (§10-5); a tampered hash is refused
        ok = [dict(s) for s in m["skills"]]
        ok[i]["body"] = ok[i]["body"] + "\ntoken=$OADEV_TOKEN\n" + "A" * 60 + "\n"
        ok[i]["content_sha256"] = None
        assert _sync(client, workspace, bit, {**m, "skills": ok}).json()["data"]["sync"]["counts"]["changed"] == 1
        ok[i]["content_sha256"] = "0" * 64
        assert _sync(client, workspace, bit, {**m, "skills": ok}).json()["data"]["sync"]["counts"]["rejected"] == 1
        # excluded roots are refused even if a manifest carries them
        r = _sync(client, workspace, bit, {**m, "skills": m["skills"] + [{**m["skills"][0], "source_path": "archive/old"}]})
        assert r.json()["data"]["sync"]["counts"]["excluded"] == 1
        syncs = client.get(f"/v1/oadev/skill-syncs?network={workspace['id']}", headers=bit).json()["data"]["syncs"]
        assert syncs[0]["source_commit"] == "c4f1e7a" and len(syncs) >= 8


class TestOverlayBindingsContext:
    def _world(self, client, ws, repo):
        _join(client, ws, "bit")
        pid, alpha_mid, mia_mid = _setup(client, ws)
        _sync(client, ws, _agent(ws, "bit"), _manifest(repo)[0])
        return pid, alpha_mid, mia_mid, _by_path(client, ws, _agent(ws, "bit"))

    def test_overlay_is_base_side_and_survives_sync(self, client, workspace, db, people, repo):
        _, _, _, paths = self._world(client, workspace, repo)
        adam, s = _bearer("adam", workspace), paths["pstack/architect"]
        url = f"/v1/oadev/skills/{s['id']}"
        put = lambda body, h=adam: client.put(url, json={"network": workspace["id"], **body}, headers=h)  # noqa: E731
        assert put({"expected_version": 1, "phases": ["design"]}, _agent(workspace)).status_code == 403
        assert put({"phases": ["design"]}).status_code == 400                           # expected_version
        assert put({"expected_version": 1, "phases": ["planning"]}).status_code == 400  # PHASES only
        assert put({"expected_version": 1, "name": "x"}).status_code == 400             # from the repository
        r = put({"expected_version": 1, "phases": ["design"], "roles": ["designer"], "tags": ["principle"]})
        assert r.status_code == 200 and r.json()["data"]["skill"]["version"] == 2
        assert put({"expected_version": 1, "tags": []}).status_code == 409
        _sync(client, workspace, _agent(workspace, "bit"), _manifest(repo)[0])
        again = client.get(f"{url}?network={workspace['id']}", headers=adam).json()["data"]["skill"]
        assert (again["phases"], again["roles"], again["tags"]) == (["design"], ["designer"], ["principle"])
        hits = client.get(f"/v1/oadev/skills?network={workspace['id']}&phase=design", headers=adam).json()["data"]["skills"]
        assert [h["source_path"] for h in hits] == ["pstack/architect"]
        # a manual skill: everything editable, sync leaves it alone
        r = client.post("/v1/oadev/skills", json={"network": workspace["id"], "source_path": "local/runbook", "name": "runbook",
                        "description": "試作の受け入れ手順", "body": "# 手順"}, headers=adam)
        assert r.status_code == 200 and r.json()["data"]["skill"]["origin"] == "manual"
        assert client.post("/v1/oadev/skills", json={"network": workspace["id"], "source_path": "../x", "name": "x",
                           "body": "y"}, headers=adam).status_code == 400
        c = _sync(client, workspace, _agent(workspace, "bit"), _manifest(repo)[0]).json()["data"]["sync"]["counts"]
        assert c["archived"] == 0

    def test_bindings_and_for_context(self, client, workspace, db, people, repo):
        pid, alpha_mid, mia_mid, paths = self._world(client, workspace, repo)
        ws, bit, alpha = workspace, _agent(workspace, "bit"), _agent(workspace)
        arch, tdd, hand = paths["pstack/architect"], paths["pstack/tdd"], paths["skills/agent-handoff"]
        client.put(f"/v1/oadev/skills/{tdd['id']}", json={"network": ws["id"], "expected_version": 1, "phases": ["test"],
                   "roles": ["reviewer"]}, headers=bit)

        def bind(h=bit, **b):
            return client.post("/v1/oadev/skill-bindings", json={"network": ws["id"], "project_id": pid, **b}, headers=h)
        assert bind(alpha, skill_id=arch["id"]).status_code == 403                    # owner action
        assert bind(skill_id=arch["id"], phase="planning").status_code == 400
        assert bind(skill_id=arch["id"], member_id=mia_mid, pinned_version=9).status_code == 400
        b1 = bind(skill_id=arch["id"], phase="design", note="設計で読む")
        assert b1.status_code == 200
        assert bind(skill_id=arch["id"], phase="design").status_code == 409
        assert bind(skill_id=hand["id"], member_id=alpha_mid, pinned_version=1).status_code == 200
        assert bind(skill_id=hand["id"], member_id=mia_mid).status_code == 200
        assert len(client.get(f"/v1/projects/{pid}/skill-bindings?network={ws['id']}", headers=alpha).json()["data"]["bindings"]) == 3

        def ctx(h=alpha, **q):
            params = "&".join(f"{k}={v}" for k, v in {"network": ws["id"], "project_id": pid, **q}.items())
            r = client.get(f"/v1/oadev/skills/for-context?{params}", headers=h)
            assert r.status_code == 200, r.text
            return r.json()["data"]
        # alpha's own context (member resolved from the caller): its binding + the design one at the design phase
        d = ctx(phase="design")
        assert d["context"]["member_id"] == alpha_mid
        assert sorted(x["source_path"] for x in d["bound"]) == ["pstack/architect", "skills/agent-handoff"]
        assert all("body" not in x for x in d["bound"] + d["suggested"])
        # at the test phase: the design binding drops out, tdd is suggested by its phase
        d = ctx(phase="test")
        assert [x["source_path"] for x in d["bound"]] == ["skills/agent-handoff"]
        assert [(x["source_path"], x["why"]) for x in d["suggested"]] == [("pstack/tdd", ["phase:test"])]
        assert [x["source_path"] for x in ctx(role="reviewer")["suggested"]] == ["pstack/tdd"]
        assert [x["source_path"] for x in ctx(q="kicad")["suggested"]] == ["skills/kicad-pcb", "skills/kicad-schematic"]
        # mia's member binding is not alpha's
        assert "skills/agent-handoff" in [x["source_path"] for x in ctx(member_id=mia_mid, phase="test")["bound"]]
        # a pinned binding tells when a newer body exists
        _w(repo, "skills/agent-handoff/SKILL.md", "---\nname: agent-handoff\ndescription: v2\n---\n")
        _sync(client, ws, bit, _manifest(repo)[0])
        pinned = ctx(phase="test")["bound"][0]["bindings"][0]
        assert pinned["pinned_version"] == 1 and pinned["newer_available"] is True
        # by task: phase and member come from the task
        t = client.post(f"/v1/projects/{pid}/tasks", json={"network": ws["id"], "title": "設計", "member_id": alpha_mid,
                        "phase": "design"}, headers=bit).json()["data"]["task"]
        d = client.get(f"/v1/oadev/skills/for-context?network={ws['id']}&task_id={t['id']}", headers=alpha).json()["data"]
        assert d["context"]["phase"] == "design" and "pstack/architect" in [x["source_path"] for x in d["bound"]]
        assert client.get(f"/v1/oadev/skills/for-context?network={ws['id']}", headers=alpha).status_code == 400
        # unbinding is an owner action too
        bid = b1.json()["data"]["binding"]["id"]
        assert client.delete(f"/v1/oadev/skill-bindings/{bid}?network={ws['id']}", headers=alpha).status_code == 403
        assert client.delete(f"/v1/oadev/skill-bindings/{bid}?network={ws['id']}", headers=bit).status_code == 200

    def test_export_json_and_sqlite(self, client, workspace, db, people, repo):
        self._world(client, workspace, repo)
        alpha = _agent(workspace)
        j = client.get(f"/v1/oadev/skills/export?network={workspace['id']}", headers=alpha).json()["data"]["skills"]
        assert len(j) == 12 and all(r["body"] for r in j)
        r = client.get(f"/v1/oadev/skills/export?network={workspace['id']}&format=sqlite", headers=alpha)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.sqlite3")
        fd, path = tempfile.mkstemp(suffix=".sqlite")
        with os.fdopen(fd, "wb") as f:
            f.write(r.content)
        con = sqlite3.connect(path)
        assert con.execute("select count(*), sum(on_map) from skills").fetchone() == (12, 9)
        assert con.execute("select when_json from skills where source_path='pstack/tdd'").fetchone()[0] == '["テストから書く"]'
        con.close()
        os.unlink(path)
        assert client.get(f"/v1/oadev/skills/export?network={workspace['id']}&format=csv", headers=alpha).status_code == 400


def test_every_skill_route_writes_audit(client, workspace, db, people, repo):
    from tests.test_oadev_templates_envs import _actions
    _join(client, workspace, "bit")
    pid, alpha_mid, _ = _setup(client, workspace)
    bit, adam, ws = _agent(workspace, "bit"), _bearer("adam", workspace), workspace
    hit = set()

    def check(key, resp):
        assert resp.status_code == 200, (key, resp.text)
        assert SKILL_EXPECTED[key] in _actions(db)[check.seen:], key
        check.seen = len(_actions(db))
        hit.add(key)
        return resp.json()["data"]
    check.seen = len(_actions(db))
    check(("POST", "/v1/oadev/skills/sync"), _sync(client, ws, bit, _manifest(repo)[0]))
    sid = check(("POST", "/v1/oadev/skills"), client.post("/v1/oadev/skills", json={"network": ws["id"], "source_path": "local/a",
                "name": "a", "body": "# a"}, headers=adam))["skill"]["id"]
    check(("PUT", "/v1/oadev/skills/{sid}"), client.put(f"/v1/oadev/skills/{sid}", json={"network": ws["id"],
          "expected_version": 1, "tags": ["t"]}, headers=adam))
    bid = check(("POST", "/v1/oadev/skill-bindings"), client.post("/v1/oadev/skill-bindings", json={"network": ws["id"],
                "project_id": pid, "skill_id": sid}, headers=bit))["binding"]["id"]
    check(("DELETE", "/v1/oadev/skill-bindings/{bid}"),
          client.delete(f"/v1/oadev/skill-bindings/{bid}?network={ws['id']}", headers=bit))
    check(("DELETE", "/v1/oadev/skills/{sid}"), client.delete(f"/v1/oadev/skills/{sid}?network={ws['id']}", headers=adam))
    assert hit == set(SKILL_EXPECTED)
