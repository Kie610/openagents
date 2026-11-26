#!/usr/bin/env python3
"""Build the skills manifest from a checkout (mirror) of the skills repository
and optionally push it to the base (OAdev fork, prototype 11).

    python build_manifest.py <repo-dir> [--out manifest.json] [--commit SHA] [--repo Kie610/ai-agent-skills]
                             [--post https://host/v1/oadev/skills/sync --network <workspace-id> [--agent bit]]
                             [--confirm-mass-archive] [--prefix S=skills ...]

Standard library only, so it runs next to the mirror sync without a venv.
The token for --post is read from the environment (OADEV_TOKEN) and never
printed. Nothing in the repository is changed.

What goes in (design memo §10):
- every SKILL.md except under archive/ and docs/ (counted as excluded);
- per skill: source_path (the folder), frontmatter name / description, the
  whole SKILL.md text, the other files of the folder (sha256 / size; text
  only when UTF-8 and <= 256KB), and content_sha256 over all of them;
- on_map / when: reachable from the "スキルマップ" table of global/common.md,
  or from a sub-map it points to (pstack/MAP.md). The table's condition cell
  becomes `when`; a row naming several skills gives each the condition.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request

FILE_TEXT_CAP = 256 * 1024
EXCLUDED_ROOTS = ("archive/", "docs/")
SKIP_DIRS = {".git", "__pycache__", "node_modules"}
DEFAULT_PREFIX = {"S": "skills", "V": "vendor", "P": "pstack", "A": "archive"}
MAP_FILE = "global/common.md"
MAP_HEADING = "スキルマップ"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def content_hash(body_sha: str, files: list) -> str:
    """Same definition as app/oadev/skills.py content_hash."""
    rows = sorted([("SKILL.md", body_sha)] + [(f["path"], f["sha256"]) for f in files])
    return hashlib.sha256("".join(f"{p}\0{s}\n" for p, s in rows).encode("utf-8")).hexdigest()


def parse_frontmatter(text: str) -> dict:
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out, key, block = {}, None, []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            if key and block:
                out[key] = " ".join(x.strip() for x in block).strip()
            key, value, block = m.group(1), m.group(2).strip(), []
            if value in (">", "|", ">-", "|-"):
                continue
            out[key] = value.strip("'\"")
            key = None if value else key
        elif key:
            block.append(line)
    if key and block:
        out[key] = " ".join(x.strip() for x in block).strip()
    return out


def first_heading(text: str):
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def find_skills(repo: str):
    found = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        if "SKILL.md" in files:
            found.append(os.path.relpath(root, repo).replace(os.sep, "/"))
    return sorted(found)


def folder_files(repo: str, folder: str, skill_folders: set):
    base = os.path.join(repo, folder)
    out = []
    for root, dirs, files in os.walk(base):
        rel_root = os.path.relpath(root, repo).replace(os.sep, "/")
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and f"{rel_root}/{d}" not in skill_folders)
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(root, name), base).replace(os.sep, "/")
            if rel == "SKILL.md":
                continue
            with open(os.path.join(root, name), "rb") as f:
                data = f.read()
            entry = {"path": rel, "sha256": sha256_bytes(data), "size": len(data)}
            if len(data) <= FILE_TEXT_CAP and b"\0" not in data:
                try:
                    entry["text"] = data.decode("utf-8")
                except UnicodeDecodeError:
                    pass
            out.append(entry)
    return out


# --- the map -----------------------------------------------------------------

def _cells(line: str):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _tables(text: str):
    """Rows (list of cells) of every markdown table, without header / separator rows."""
    rows, header_seen = [], False
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            header_seen = False
            continue
        cells = _cells(line)
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            header_seen = True
            continue
        if header_seen:
            rows.append(cells)
    return rows


def _section(text: str, heading: str) -> str:
    out, level = [], None
    for line in text.splitlines():
        m = re.match(r"^(#+)\s+(.*)$", line)
        if m:
            if level is not None and len(m.group(1)) <= level:
                break
            if level is None and heading in m.group(2):
                level = len(m.group(1))
                continue
        if level is not None:
            out.append(line)
    return "\n".join(out)


def parse_prefixes(text: str, top_dirs: set) -> dict:
    """`S/` = skills/ style definitions near the map; falls back to DEFAULT_PREFIX."""
    found = {}
    dirs = "|".join(re.escape(d) for d in sorted(top_dirs, key=len, reverse=True))
    if not dirs:
        return dict(DEFAULT_PREFIX)
    for line in text.splitlines():
        marks = list(re.finditer(r"`([A-Z])/`", line))
        for i, m in enumerate(marks):
            # only the text between this prefix and the next one defines it
            tail = line[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(line)]
            d = re.search(rf"(?<![\w-])({dirs})/", tail)
            if d:
                found.setdefault(m.group(1), d.group(1))
    return {**DEFAULT_PREFIX, **found}


def _clean_condition(c: str) -> str:
    c = re.sub(r"<br\s*/?>", " ", c)
    c = re.sub(r"[`*_]", "", c)
    return " ".join(c.split())


def _path_tokens(cell: str):
    ticked = re.findall(r"`([^`]+)`", cell)
    raw = ticked or re.split(r"[、,，\s]+|<br\s*/?>", cell)
    return [t.strip() for t in raw if t.strip() and "/" in t or t.strip().endswith(".md")]


class MapReader:
    def __init__(self, repo: str, skill_folders: set, prefixes: dict):
        self.repo, self.skill_folders, self.prefixes = repo, skill_folders, prefixes
        self.when = {}            # folder -> [conditions]
        self.unresolved = []
        self.rows = 0
        self.maps_read = []

    def _resolve(self, token: str, base: str):
        t = token.strip().strip("<>").split("#")[0]
        t = re.sub(r"^\.?/", "", t)
        m = re.match(r"^([A-Z])/(.*)$", t)
        if m and m.group(1) in self.prefixes:
            t = f"{self.prefixes[m.group(1)]}/{m.group(2)}"
        elif not any(t.startswith(d + "/") for d in {p.split("/")[0] for p in self.skill_folders} | {"global", "pstack"}):
            t = f"{base}/{t}" if base else t
        t = re.sub(r"/+", "/", t).rstrip("/")
        if t.endswith("/SKILL.md"):
            t = t[: -len("/SKILL.md")]
        return t

    def read(self, rel: str, *, section=None, depth=0):
        path = os.path.join(self.repo, rel)
        if not os.path.isfile(path) or depth > 2:
            self.unresolved.append(rel)
            return
        self.maps_read.append(rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if section:
            text = _section(text, section)
        base = os.path.dirname(rel).replace(os.sep, "/")
        for cells in _tables(text):
            if len(cells) < 2:
                continue
            cond, paths = _clean_condition(cells[0]), " ".join(cells[1:])
            tokens = _path_tokens(paths)
            if not tokens:
                continue
            self.rows += 1
            for tok in tokens:
                target = self._resolve(tok, base)
                if target in self.skill_folders:
                    lst = self.when.setdefault(target, [])
                    if cond and cond not in lst:
                        lst.append(cond)
                elif target.endswith(".md") and os.path.isfile(os.path.join(self.repo, target)):
                    if target not in self.maps_read:
                        self.read(target, depth=depth + 1)
                else:
                    self.unresolved.append(tok)


# --- build -------------------------------------------------------------------

def build(repo: str, *, commit=None, source_repo=None, prefixes=None):
    repo = os.path.abspath(repo)
    all_folders = find_skills(repo)
    excluded = [p for p in all_folders if any((p + "/").startswith(r) for r in EXCLUDED_ROOTS)]
    folders = [p for p in all_folders if p not in excluded]
    skill_folders = set(all_folders)
    map_text = ""
    if os.path.isfile(os.path.join(repo, MAP_FILE)):
        with open(os.path.join(repo, MAP_FILE), encoding="utf-8") as f:
            map_text = f.read()
    top_dirs = {d for d in os.listdir(repo) if os.path.isdir(os.path.join(repo, d)) and d not in SKIP_DIRS}
    used_prefixes = {**parse_prefixes(map_text, top_dirs), **(prefixes or {})}
    reader = MapReader(repo, skill_folders, used_prefixes)
    reader.read(MAP_FILE, section=MAP_HEADING)
    skills, problems = [], []
    for folder in folders:
        with open(os.path.join(repo, folder, "SKILL.md"), "rb") as f:
            raw = f.read()
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            problems.append(f"{folder}: SKILL.md is not UTF-8")
            continue
        fm = parse_frontmatter(body)
        files = folder_files(repo, folder, skill_folders)
        skills.append({
            "source_path": folder,
            "name": fm.get("name") or folder.rsplit("/", 1)[-1],
            "title": first_heading(body),
            "description": fm.get("description"),
            "frontmatter": fm,
            "when": reader.when.get(folder, []),
            "on_map": folder in reader.when,
            "body": body,
            "files": files,
            "content_sha256": content_hash(sha256_bytes(raw), files),
        })
    if commit is None:
        try:
            commit = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                                    check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            commit = None
    manifest = {"source_repo": source_repo, "source_commit": commit, "skills": skills}
    report = {
        "skill_md_found": len(all_folders), "excluded": len(excluded), "in_manifest": len(skills),
        "on_map": sum(1 for s in skills if s["on_map"]),
        "on_map_excluded_roots": sorted(p for p in reader.when if p in excluded),
        "map_rows": reader.rows, "maps_read": reader.maps_read, "prefixes": used_prefixes,
        "unresolved": sorted(set(reader.unresolved)),
        "files": sum(len(s["files"]) for s in skills),
        "files_with_text": sum(1 for s in skills for f in s["files"] if "text" in f),
        "files_path_sha_only": sorted(f"{s['source_path']}/{f['path']}" for s in skills for f in s["files"] if "text" not in f),
        "problems": problems,
    }
    return manifest, report


def post(url: str, network: str, agent: str, manifest: dict, confirm: bool):
    token = os.environ.get("OADEV_TOKEN")
    if not token:
        sys.exit("OADEV_TOKEN is not set")
    data = json.dumps({"network": network, **manifest, "confirm_mass_archive": confirm}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json", "X-Workspace-Token": token, "X-Agent-Name": agent})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("repo")
    ap.add_argument("--out")
    ap.add_argument("--commit")
    ap.add_argument("--repo-name", default="Kie610/ai-agent-skills")
    ap.add_argument("--prefix", action="append", default=[], help="override a map prefix, e.g. S=skills")
    ap.add_argument("--post")
    ap.add_argument("--network")
    ap.add_argument("--agent", default="bit")
    ap.add_argument("--confirm-mass-archive", action="store_true")
    a = ap.parse_args(argv)
    prefixes = dict(p.split("=", 1) for p in a.prefix)
    manifest, report = build(a.repo, commit=a.commit, source_repo=a.repo_name, prefixes=prefixes)
    text = json.dumps(manifest, ensure_ascii=False)
    report["manifest_bytes"] = len(text.encode("utf-8"))
    report["source_commit"] = manifest["source_commit"]
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if a.post:
        if not a.network:
            sys.exit("--network is required with --post")
        status, res = post(a.post, a.network, a.agent, manifest, a.confirm_mass_archive)
        print(json.dumps({"status": status, "counts": (res.get("data") or {}).get("sync", {}).get("counts"),
                          "message": res.get("message")}, ensure_ascii=False))
        return 0 if status == 200 else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
