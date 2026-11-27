"""Skills: the skill map as an index, bodies copied per version (OAdev fork, prototype 11).

    GET    /v1/oadev/skills?network=&q=&phase=&role=&tag=&on_map=true|false|all&include_archived=&limit=
    GET    /v1/oadev/skills/for-context?network=&project_id=|task_id=&phase=&member_id=&role=&q=&limit=
    GET    /v1/oadev/skills/export?network=&format=json|sqlite
    GET    /v1/oadev/skills/{sid}?network=
    GET    /v1/oadev/skills/{sid}/body?network=&version=&file=
    POST   /v1/oadev/skills {network, source_path, name, ...body}           admin / bit (manual, not via sync)
    PUT    /v1/oadev/skills/{sid} {network, expected_version, phases?, roles?, tags?, ...}   admin / bit
    DELETE /v1/oadev/skills/{sid}?network=                               archive, admin / bit
    POST   /v1/oadev/skills/sync {network, source_repo, source_commit, skills: [...], confirm_mass_archive?}
    GET    /v1/projects/{id}/skill-bindings?network=
    POST   /v1/oadev/skill-bindings {network, project_id, skill_id, phase?, member_id?, pinned_version?, note?}
    DELETE /v1/oadev/skill-bindings/{bid}?network=

The repository (Kie610/ai-agent-skills) stays the source of truth (Q1): a
script after the mirror sync builds a manifest (ops/oadev/skills/) and pushes
it here; the backend never fetches. Each skill keeps its bodies per version
(SKILL.md text, other files' text up to FILE_TEXT_CAP, larger or binary files
only path / sha256 / size), so the body read is the one the index describes.

Index rows are unique by source_path (names repeat upstream). on_map marks the
skills reachable from the map (global/common.md, pstack/MAP.md); others are
kept but left out of the default index. `when` holds the map's conditions.
phases / roles are a base-side overlay — set by PUT only, sync never touches
them; tags from the manifest win only when the manifest has some.

Keyword matching (q) is done in Python over name / description / tags / when
(Q2); the prototype-5 rule that only docsearch uses ILIKE stays.

Reading the index and bodies: any workspace member (people and agents).
Changing the index and syncing: signed-in workspace admin or bit. Bindings:
owner actions of the project (prototype 2 line).
"""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from typing import List, Optional

from fastapi import Depends, Header, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.docs import _shared_manager
from app.oadev.envs import _SECRETISH, looks_secret
from app.oadev.models import (
    PHASES, OadevSkill as Skill, OadevSkillBinding as Binding, OadevSkillSync as Sync,
    OadevSkillVersion as SkillVersion, OadevTemplateExpansion, ProjectMember, ProjectTask, _now,
)
from app.oadev.projects_router import _get_project, _is_uuid, _load_project, _load_view, router
from app.response import ResponseCode, json_response, success_response

FILE_TEXT_CAP = 256 * 1024
BODY_CAP = 1024 * 1024
MAX_SKILLS = 2000
MAX_FILES = 500
EXCLUDED_ROOTS = ("archive/", "docs/")
_ROLE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_TAG = re.compile(r"^[^\s,]{1,40}$")
MAX_LIST = 20
# Files and bodies: explicit key shapes only (the long-run rule misfires on source code, §10-5),
# and placeholders such as token=$TOKEN or password=<...> are not secrets.
_FILE_SECRETISH = [
    re.compile(r"(?i)\b(token|password|passwd|secret|api[_-]?key|access[_-]?key)\s*[=:]\s*(?![$<{\[(*'\"`]|\.\.\.|x{3,})"
               r"[A-Za-z0-9_\-./+]{12,}"),
] + [p for p in _SECRETISH[1:] if p.pattern not in (r"[A-Za-z0-9+]{40,}={0,2}",)]


def file_looks_secret(text: Optional[str]) -> bool:
    return bool(text) and any(p.search(text) for p in _FILE_SECRETISH)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(body_sha: str, files: list) -> str:
    """Same definition as ops/oadev/skills/build_manifest.py: sorted 'path\\0sha\\n' lines."""
    rows = sorted([("SKILL.md", body_sha)] + [(f["path"], f["sha256"]) for f in files])
    return hashlib.sha256("".join(f"{p}\0{s}\n" for p, s in rows).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------

class SkillBody(BaseModel):
    network: str
    source_path: Optional[str] = None
    name: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    when: Optional[List[str]] = None
    phases: Optional[List[str]] = None
    roles: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    on_map: Optional[bool] = None
    body: Optional[str] = None
    expected_version: Optional[int] = None


class SyncBody(BaseModel):
    network: str
    source_repo: Optional[str] = None
    source_commit: Optional[str] = None
    skills: List[dict] = []
    confirm_mass_archive: bool = False


class BindingBody(BaseModel):
    network: str
    project_id: str
    skill_id: str
    phase: Optional[str] = None
    member_id: Optional[str] = None
    pinned_version: Optional[int] = None
    note: Optional[str] = None


def _clean_path(p) -> Optional[str]:
    p = str(p or "").strip().replace("\\", "/").strip("/")
    if not p or p.startswith("~") or ":" in p or any(part in ("", ".", "..") for part in p.split("/")):
        return None
    return p[:400]


def _clean_list(values, check, what):
    out = []
    for v in values or []:
        v = str(v).strip()
        if not check(v):
            return None, f"bad {what}: {v[:40]}"
        if v not in out:
            out.append(v)
    if len(out) > MAX_LIST:
        return None, f"at most {MAX_LIST} {what}"
    return out, None


def _clean_overlay(body: SkillBody):
    out = {}
    if body.phases is not None:
        v, e = _clean_list(body.phases, lambda x: x in PHASES, "phase")
        if e:
            return None, e
        out["phases"] = v
    if body.roles is not None:
        v, e = _clean_list(body.roles, lambda x: bool(_ROLE.match(x)), "role")
        if e:
            return None, e
        out["roles"] = v
    if body.tags is not None:
        v, e = _clean_list(body.tags, lambda x: bool(_TAG.match(x)), "tag")
        if e:
            return None, e
        out["tags"] = v
    return out, None


def _when(values) -> list:
    out = []
    for v in values or []:
        v = " ".join(str(v).split())[:500]
        if v and v not in out:
            out.append(v)
    return out[:MAX_LIST]


def _index(s: Skill) -> dict:
    return {"id": s.id, "name": s.name, "title": s.title, "description": s.description, "when": s.when or [],
            "on_map": bool(s.on_map), "phases": s.phases or [], "roles": s.roles or [], "tags": s.tags or [],
            "source_path": s.source_path, "source_repo": s.source_repo, "current_version": s.current_seq,
            "origin": s.origin, "status": s.status, "version": s.version,
            "body_path": f"/v1/oadev/skills/{s.id}/body"}


def _haystack(s: Skill) -> str:
    return " ".join([s.name or "", s.title or "", s.description or "", *(s.tags or []), *(s.when or [])]).casefold()


def _matches(s: Skill, q: Optional[str]) -> bool:
    terms = (q or "").casefold().split()
    if not terms:
        return True
    hay = _haystack(s)
    return all(t in hay for t in terms)


def _load_skill(db, network, token, authorization, sid, *, manage=False):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, err
    s = db.get(Skill, sid) if _is_uuid(sid) else None
    if s is None or str(s.workspace_id) != ctx.wid:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Skill not found")
    if manage and not _shared_manager(ctx):
        return None, None, json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) changes skills")
    return ctx, s, None


def _current(db, s: Skill, seq: Optional[int] = None) -> Optional[SkillVersion]:
    want = seq or s.current_seq
    if want is None:
        return None
    return db.execute(select(SkillVersion).where(SkillVersion.skill_id == s.id, SkillVersion.seq == want)).scalar_one_or_none()


def _new_version(db, s: Skill, *, body, files, file_bodies, frontmatter, commit, sha):
    seq = (s.current_seq or 0) + 1
    db.add(SkillVersion(skill_id=s.id, seq=seq, source_commit=commit, content_sha256=sha, body=body,
                        frontmatter=frontmatter or {}, files=files, file_bodies=file_bodies))
    s.current_seq = seq
    return seq


# ---------------------------------------------------------------------------
# Reading (fixed paths first: /for-context and /export before /{sid})
# ---------------------------------------------------------------------------

@router.get("/oadev/skills")
def list_skills(network: str = Query(...), q: Optional[str] = Query(None), phase: Optional[str] = Query(None),
                role: Optional[str] = Query(None), tag: Optional[str] = Query(None), on_map: str = Query("true"),
                include_archived: bool = Query(False), limit: int = Query(200, ge=1, le=500),
                db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    stmt = select(Skill).where(Skill.workspace_id == ctx.workspace.id)
    if not include_archived:
        stmt = stmt.where(Skill.status == "active")
    rows = []
    for s in db.execute(stmt.order_by(Skill.source_path)).scalars():
        if on_map != "all" and bool(s.on_map) != (on_map != "false"):
            continue
        if phase and phase not in (s.phases or []):
            continue
        if role and role not in (s.roles or []):
            continue
        if tag and tag not in (s.tags or []):
            continue
        if _matches(s, q):
            rows.append(s)
    return success_response({"skills": [_index(s) for s in rows[:limit]], "total": len(rows), "can_manage": _shared_manager(ctx)})


def _member_roles(db, project_id: str, member_id: Optional[str]) -> set:
    """Roles a member holds in this project through prototype-10 expansions."""
    if not member_id:
        return set()
    out = set()
    for x in db.execute(select(OadevTemplateExpansion).where(OadevTemplateExpansion.project_id == project_id)).scalars():
        for key, v in (x.bindings or {}).items():
            if isinstance(v, dict) and v.get("member_id") == member_id:
                out.add(key)
    return out


@router.get("/oadev/skills/for-context")
def for_context(network: str = Query(...), project_id: Optional[str] = Query(None), task_id: Optional[str] = Query(None),
                phase: Optional[str] = Query(None), member_id: Optional[str] = Query(None), role: Optional[str] = Query(None),
                q: Optional[str] = Query(None), limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    task = None
    if task_id:
        ctx, err = _load_view(db, network, x_workspace_token, authorization)
        if err:
            return err
        task = db.get(ProjectTask, task_id) if _is_uuid(task_id) else None
        if task is None or _get_project(db, ctx, task.project_id) is None:
            return json_response(ResponseCode.NOT_FOUND, "Task not found")
        project_id = project_id or task.project_id
        if project_id != task.project_id:
            return json_response(ResponseCode.BAD_REQUEST, "task_id belongs to another project")
    if not project_id:
        return json_response(ResponseCode.BAD_REQUEST, "project_id or task_id is required")
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if phase and phase not in PHASES:
        return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
    members = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id)).scalars().all()
    if task is not None:
        phase = phase or task.phase
        member_id = member_id or task.member_id
    if member_id is None:   # "my context": the caller's own member row
        me = next((m for m in members if wi.caller_is(db, ctx, m)), None)
        member_id = me.id if me else None
    elif member_id not in {m.id for m in members}:
        return json_response(ResponseCode.BAD_REQUEST, "member_id is not a member of this project")
    roles = {role} if role else _member_roles(db, project.id, member_id)
    context = {"project_id": project.id, "task_id": task.id if task else None, "phase": phase, "member_id": member_id,
               "roles": sorted(roles)}

    bound, seen = [], set()
    for b in db.execute(select(Binding).where(Binding.project_id == project.id).order_by(Binding.created_at)).scalars():
        # a binding narrows by what it names; an unnamed context field does not exclude it
        if b.phase and phase and b.phase != phase:
            continue
        if b.member_id and member_id and b.member_id != member_id:
            continue
        s = db.get(Skill, b.skill_id)
        if s is None or not _matches(s, q):
            continue
        hit = {"binding_id": b.id, "phase": b.phase, "member_id": b.member_id, "pinned_version": b.pinned_seq,
               "newer_available": bool(b.pinned_seq and s.current_seq and s.current_seq > b.pinned_seq)}
        if s.id in seen:
            next(x for x in bound if x["id"] == s.id)["bindings"].append(hit)
            continue
        seen.add(s.id)
        bound.append({**_index(s), "bindings": [hit]})
    suggested = []
    if phase or roles or q:
        for s in db.execute(select(Skill).where(Skill.workspace_id == ctx.workspace.id, Skill.status == "active",
                                                Skill.on_map == 1).order_by(Skill.source_path)).scalars():
            if s.id in seen:
                continue
            why = []
            if phase and phase in (s.phases or []):
                why.append(f"phase:{phase}")
            why += [f"role:{r}" for r in sorted(roles & set(s.roles or []))]
            if q and _matches(s, q):
                why.append("keyword")
            if why and (not q or "keyword" in why):
                suggested.append({**_index(s), "why": why})
    return success_response({"context": context, "bound": bound[:limit], "suggested": suggested[:limit],
                             "total": {"bound": len(bound), "suggested": len(suggested)}})


def _export_rows(db, ctx):
    out = []
    for s in db.execute(select(Skill).where(Skill.workspace_id == ctx.workspace.id, Skill.status == "active")
                        .order_by(Skill.source_path)).scalars():
        v = _current(db, s)
        out.append({**{k: x for k, x in _index(s).items() if k != "body_path"},
                    "source_commit": v.source_commit if v else None,
                    "content_sha256": v.content_sha256 if v else None, "body": v.body if v else None,
                    "files": v.files if v else []})
    return out


@router.get("/oadev/skills/export")
def export_skills(network: str = Query(...), format: str = Query("json"), db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """A read-only copy of the index and the current bodies, to open outside the base (§9 ①)."""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    rows = _export_rows(db, ctx)
    if format == "json":
        return success_response({"skills": rows, "exported_at": _now().isoformat()})
    if format != "sqlite":
        return json_response(ResponseCode.BAD_REQUEST, "format must be json or sqlite")
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    try:
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE skills (id TEXT PRIMARY KEY, source_path TEXT UNIQUE, source_repo TEXT, name TEXT, "
                    "title TEXT, description TEXT, when_json TEXT, on_map INTEGER, phases_json TEXT, roles_json TEXT, "
                    "tags_json TEXT, version INTEGER, source_commit TEXT, content_sha256 TEXT, body TEXT, files_json TEXT)")
        con.executemany("INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (r["id"], r["source_path"], r["source_repo"], r["name"], r["title"], r["description"],
             json.dumps(r["when"], ensure_ascii=False), int(r["on_map"]), json.dumps(r["phases"]), json.dumps(r["roles"]),
             json.dumps(r["tags"], ensure_ascii=False), r["current_version"], r["source_commit"], r["content_sha256"],
             r["body"], json.dumps(r["files"], ensure_ascii=False)) for r in rows])
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('exported_at', ?), ('note', ?)",
                    (_now().isoformat(), "read-only copy; the repository is the source of truth"))
        con.commit()
        con.close()
        with open(path, "rb") as f:
            data = f.read()
    finally:
        os.unlink(path)
    return Response(content=data, media_type="application/vnd.sqlite3",
                    headers={"Content-Disposition": 'attachment; filename="oadev-skills.sqlite"'})


@router.get("/oadev/skills/{sid}")
def get_skill(sid: str, network: str = Query(...), db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, s, err = _load_skill(db, network, x_workspace_token, authorization, sid)
    if err:
        return err
    versions = db.execute(select(SkillVersion.seq, SkillVersion.source_commit, SkillVersion.content_sha256,
                                 SkillVersion.created_at).where(SkillVersion.skill_id == s.id)
                          .order_by(SkillVersion.seq)).all()
    return success_response({"skill": _index(s), "versions": [
        {"version": v.seq, "source_commit": v.source_commit, "content_sha256": v.content_sha256,
         "created_at": v.created_at.isoformat() if v.created_at else None} for v in versions], "can_manage": _shared_manager(ctx)})


@router.get("/oadev/skills/{sid}/body")
def get_body(sid: str, network: str = Query(...), version: Optional[int] = Query(None), file: Optional[str] = Query(None),
             db: Session = Depends(get_db),
             x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """The lazy read: one skill's SKILL.md (or one of its files) at a version."""
    ctx, s, err = _load_skill(db, network, x_workspace_token, authorization, sid)
    if err:
        return err
    v = _current(db, s, version)
    if v is None:
        return json_response(ResponseCode.NOT_FOUND, "No such version")
    head = {"skill_id": s.id, "name": s.name, "source_path": s.source_path, "version": v.seq,
            "current_version": s.current_seq, "source_commit": v.source_commit, "content_sha256": v.content_sha256}
    if file:
        entry = next((f for f in v.files or [] if f["path"] == file), None)
        if entry is None:
            return json_response(ResponseCode.NOT_FOUND, "No such file in this skill")
        if not entry.get("stored"):
            return json_response(ResponseCode.NOT_FOUND,
                                 f"Not kept here (binary or over {FILE_TEXT_CAP // 1024}KB); read {s.source_path}/{file} "
                                 f"at {v.source_commit or 'the synced commit'} in the repository (sha256 {entry['sha256']})")
        return success_response({**head, "file": entry, "text": (v.file_bodies or {}).get(file)})
    return success_response({**head, "body": v.body, "frontmatter": v.frontmatter or {}, "files": v.files or []})


@router.get("/projects/{project_id}/skill-bindings")
def list_bindings(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    rows = db.execute(select(Binding).where(Binding.project_id == project.id).order_by(Binding.created_at)).scalars().all()
    return success_response({"bindings": [_bout(db, b) for b in rows]})


def _bout(db, b: Binding) -> dict:
    s = db.get(Skill, b.skill_id)
    return {"id": b.id, "skill_id": b.skill_id, "skill": s.name if s else None, "source_path": s.source_path if s else None,
            "project_id": b.project_id, "phase": b.phase, "member_id": b.member_id, "pinned_version": b.pinned_seq,
            "note": b.note, "created_by": b.created_by, "created_at": b.created_at.isoformat() if b.created_at else None}


# ---------------------------------------------------------------------------
# Changing the index (admin / bit)
# ---------------------------------------------------------------------------

@router.post("/oadev/skills")
def create_skill(body: SkillBody, db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """A skill registered by hand (origin manual). Sync never archives or overwrites it."""
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) registers skills")
    path, name = _clean_path(body.source_path), (body.name or "").strip()[:120]
    if not path or not name:
        return json_response(ResponseCode.BAD_REQUEST, "source_path (relative, no '..') and name are required")
    text = body.body or ""
    if not text.strip() or len(text.encode("utf-8")) > BODY_CAP:
        return json_response(ResponseCode.BAD_REQUEST, f"body is required (max {BODY_CAP // 1024}KB)")
    if any(looks_secret(x) for x in (path, name, body.description, *(body.when or []))) or file_looks_secret(text):
        return json_response(ResponseCode.BAD_REQUEST, "This looks like a secret; skills hold no secrets")
    overlay, problem = _clean_overlay(body)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    if db.execute(select(Skill.id).where(Skill.workspace_id == ctx.workspace.id, Skill.source_path == path)).first():
        return json_response(ResponseCode.CONFLICT, "A skill with this source_path already exists")
    actor = ctx.viewer.label
    s = Skill(workspace_id=ctx.workspace.id, source_path=path, name=name, title=(body.title or "").strip()[:200] or None,
              description=(body.description or "").strip()[:2000] or None, when=_when(body.when),
              on_map=0 if body.on_map is False else 1, origin="manual", status="active", created_by=actor,
              updated_by=actor, **overlay)
    db.add(s)
    db.flush()
    sha = sha256_text(text)
    _new_version(db, s, body=text, files=[], file_bodies={}, frontmatter={}, commit=None, sha=content_hash(sha, []))
    audit.record(db, ctx, "skill.create", "skill", s.id,
                 diff=audit.created({"source_path": path, "name": name, "origin": "manual", "version": 1}))
    db.commit()
    return success_response({"skill": _index(s)})


@router.put("/oadev/skills/{sid}")
def update_skill(sid: str, body: SkillBody, db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, s, err = _load_skill(db, body.network, x_workspace_token, authorization, sid, manage=True)
    if err:
        return err
    if body.expected_version is None:
        return json_response(ResponseCode.BAD_REQUEST, "expected_version is required")
    overlay, problem = _clean_overlay(body)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    from_repo = {k for k in ("source_path", "name", "title", "description", "when", "on_map", "body")
                 if getattr(body, k) is not None}
    if s.origin == "sync" and from_repo:
        return json_response(ResponseCode.BAD_REQUEST,
                             f"{', '.join(sorted(from_repo))} come(s) from the repository; change it there and sync. "
                             "Here only phases / roles / tags")
    fields = dict(overlay)
    if s.origin == "manual":
        if body.name is not None:
            fields["name"] = body.name.strip()[:120] or s.name
        if body.title is not None:
            fields["title"] = body.title.strip()[:200] or None
        if body.description is not None:
            fields["description"] = body.description.strip()[:2000] or None
        if body.when is not None:
            fields["when"] = _when(body.when)
        if body.on_map is not None:
            fields["on_map"] = 1 if body.on_map else 0
        if any(looks_secret(str(x)) for x in (fields.get("name"), fields.get("description"), *(fields.get("when") or []))):
            return json_response(ResponseCode.BAD_REQUEST, "This looks like a secret; skills hold no secrets")
    if body.body is not None and (not body.body.strip() or len(body.body.encode("utf-8")) > BODY_CAP
                                  or file_looks_secret(body.body)):
        return json_response(ResponseCode.BAD_REQUEST, "body is empty, too large or looks like a secret")
    if not fields and body.body is None:
        return json_response(ResponseCode.BAD_REQUEST, "Nothing to change")
    before = {k: getattr(s, k) for k in fields}
    res = db.execute(update(Skill).where(Skill.id == s.id, Skill.version == body.expected_version)
                     .values(**fields, version=Skill.version + 1, updated_by=ctx.viewer.label, updated_at=_now()))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The skill changed meanwhile (expected_version)")
    db.refresh(s)
    diff = audit.changes(before, {k: getattr(s, k) for k in fields})
    if body.body is not None:
        cur = _current(db, s)
        sha = content_hash(sha256_text(body.body), [])
        if cur is None or cur.content_sha256 != sha:
            seq = _new_version(db, s, body=body.body, files=[], file_bodies={}, frontmatter={}, commit=None, sha=sha)
            diff["body_version"] = [seq - 1, seq]
    audit.record(db, ctx, "skill.update", "skill", s.id, diff=diff)
    db.commit()
    return success_response({"skill": _index(s)})


@router.delete("/oadev/skills/{sid}")
def archive_skill(sid: str, network: str = Query(...), db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Archived by hand is sticky: a later sync does not bring it back."""
    ctx, s, err = _load_skill(db, network, x_workspace_token, authorization, sid, manage=True)
    if err:
        return err
    if s.status == "archived" and s.archived_reason == "manual":
        return json_response(ResponseCode.CONFLICT, "Already archived")
    s.status, s.archived_reason, s.updated_by, s.updated_at = "archived", "manual", ctx.viewer.label, _now()
    s.version += 1
    audit.record(db, ctx, "skill.archive", "skill", s.id, diff={"status": ["active", "archived"]})
    db.commit()
    return success_response({"skill": _index(s)})


# ---------------------------------------------------------------------------
# Sync (push: the manifest comes from the mirror side; nothing is fetched here)
# ---------------------------------------------------------------------------

def _check_item(raw: dict):
    """→ (clean dict, None) or (None, reason)."""
    path = _clean_path(raw.get("source_path"))
    if not path:
        return None, "bad source_path"
    if any((path + "/").startswith(r) for r in EXCLUDED_ROOTS):
        return None, "excluded"
    name = str(raw.get("name") or "").strip()[:120] or path.rsplit("/", 1)[-1]
    body = raw.get("body")
    if not isinstance(body, str) or not body.strip():
        return None, "no SKILL.md body"
    if len(body.encode("utf-8")) > BODY_CAP:
        return None, f"SKILL.md over {BODY_CAP // 1024}KB"
    desc = str(raw.get("description") or "").strip()[:2000] or None
    when = _when(raw.get("when"))
    if any(looks_secret(x) for x in (path, name, desc, *when)):
        return None, "index field looks like a secret"
    if file_looks_secret(body):
        return None, "SKILL.md looks like it holds a secret"
    files, bodies = [], {}
    raw_files = raw.get("files") or []
    if len(raw_files) > MAX_FILES:
        return None, f"more than {MAX_FILES} files"
    for f in raw_files:
        fp = _clean_path(f.get("path"))
        sha = str(f.get("sha256") or "").lower()
        if not fp or fp == "SKILL.md" or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return None, f"bad file entry {str(f.get('path'))[:60]}"
        text = f.get("text")
        stored = False
        if isinstance(text, str):
            if sha256_text(text) != sha:
                return None, f"sha256 mismatch for {fp}"
            if len(text.encode("utf-8")) <= FILE_TEXT_CAP:
                if file_looks_secret(text):
                    return None, f"{fp} looks like it holds a secret"
                bodies[fp] = text
                stored = True
        files.append({"path": fp, "sha256": sha, "size": int(f.get("size") or 0), "stored": stored})
    files.sort(key=lambda f: f["path"])
    sha = content_hash(sha256_text(body), files)
    claimed = raw.get("content_sha256")
    if claimed and str(claimed).lower() != sha:
        return None, "content_sha256 does not match the body and files"
    tags, problem = _clean_list(raw.get("tags"), lambda x: bool(_TAG.match(x)), "tag")
    if problem:
        return None, problem
    return {"source_path": path, "name": name, "title": str(raw.get("title") or "").strip()[:200] or None,
            "description": desc, "when": when, "on_map": 1 if raw.get("on_map") else 0, "tags": tags,
            "frontmatter": raw.get("frontmatter") if isinstance(raw.get("frontmatter"), dict) else {},
            "body": body, "files": files, "file_bodies": bodies, "sha": sha}, None


@router.post("/oadev/skills/sync")
def sync_skills(body: SyncBody, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) syncs skills")
    if not body.skills:
        return json_response(ResponseCode.BAD_REQUEST, "The manifest has no skills (an empty sync would archive everything)")
    if len(body.skills) > MAX_SKILLS:
        return json_response(ResponseCode.BAD_REQUEST, f"At most {MAX_SKILLS} skills per sync")
    repo = (body.source_repo or "").strip()[:200] or None
    commit = (body.source_commit or "").strip()[:64] or None
    if looks_secret(repo) or (commit and not re.fullmatch(r"[0-9a-fA-F]{6,64}", commit)):
        return json_response(ResponseCode.BAD_REQUEST, "bad source_repo / source_commit")

    existing = {s.source_path: s for s in db.execute(select(Skill).where(Skill.workspace_id == ctx.workspace.id)).scalars()}
    counts = {k: 0 for k in ("added", "changed", "reindexed", "unchanged", "restored", "archived", "rejected", "excluded", "held")}
    details, seen = [], set()
    plan = []
    for raw in body.skills:
        item, why = _check_item(raw if isinstance(raw, dict) else {})
        path = _clean_path((raw or {}).get("source_path")) if isinstance(raw, dict) else None
        if item is None:
            key = "excluded" if why == "excluded" else "rejected"
            counts[key] += 1
            if path:
                seen.add(path)   # a rejected skill is not archived; it keeps its last good version
            details.append({"source_path": path, "result": key, "reason": why})
            continue
        if item["source_path"] in seen:
            counts["rejected"] += 1
            details.append({"source_path": item["source_path"], "result": "rejected", "reason": "listed twice"})
            continue
        seen.add(item["source_path"])
        s = existing.get(item["source_path"])
        if s is not None and s.origin == "manual":
            counts["rejected"] += 1
            details.append({"source_path": item["source_path"], "result": "rejected", "reason": "a manual skill has this path"})
            continue
        plan.append((item, s))
    gone = [s for p, s in existing.items() if s.origin == "sync" and s.status == "active" and p not in seen]
    active = sum(1 for s in existing.values() if s.origin == "sync" and s.status == "active")
    if active and len(gone) * 2 > active and not body.confirm_mass_archive:
        return json_response(ResponseCode.CONFLICT,
                             f"This sync would archive {len(gone)} of {active} skills; resend with confirm_mass_archive "
                             "if that is intended")

    actor = ctx.viewer.label
    now = _now()
    for item, s in plan:
        index = {"name": item["name"], "title": item["title"], "description": item["description"], "when": item["when"],
                 "on_map": item["on_map"], "source_repo": repo}
        if item["tags"]:
            index["tags"] = item["tags"]   # the manifest's tags win only when it has some
        if s is None:
            s = Skill(workspace_id=ctx.workspace.id, source_path=item["source_path"], origin="sync", status="active",
                      created_by=actor, updated_by=actor, **index)
            db.add(s)
            db.flush()
            _new_version(db, s, body=item["body"], files=item["files"], file_bodies=item["file_bodies"],
                         frontmatter=item["frontmatter"], commit=commit, sha=item["sha"])
            counts["added"] += 1
            details.append({"source_path": s.source_path, "result": "added", "version": 1})
            continue
        result = None
        if s.status == "archived":
            if s.archived_reason == "manual":
                counts["held"] += 1
                details.append({"source_path": s.source_path, "result": "held", "reason": "archived by hand"})
                continue
            s.status, s.archived_reason = "active", None
            result = "restored"
        cur = _current(db, s)
        if cur is None or cur.content_sha256 != item["sha"]:
            seq = _new_version(db, s, body=item["body"], files=item["files"], file_bodies=item["file_bodies"],
                               frontmatter=item["frontmatter"], commit=commit, sha=item["sha"])
            result = result or "changed"
            details.append({"source_path": s.source_path, "result": result, "version": seq})
        elif any(getattr(s, k) != v for k, v in index.items()):
            result = result or "reindexed"
            details.append({"source_path": s.source_path, "result": result})
        else:
            result = result or "unchanged"
            if result != "unchanged":
                details.append({"source_path": s.source_path, "result": result})
        counts[result] += 1
        if result != "unchanged":
            for k, v in index.items():
                setattr(s, k, v)
            s.version += 1
            s.updated_by, s.updated_at = actor, now
    for s in gone:
        s.status, s.archived_reason, s.updated_by, s.updated_at = "archived", "sync", actor, now
        s.version += 1
        counts["archived"] += 1
        details.append({"source_path": s.source_path, "result": "archived", "reason": "not in the manifest"})
    rec = Sync(workspace_id=ctx.workspace.id, source_repo=repo, source_commit=commit, actor=actor, counts=counts,
               details=details)
    db.add(rec)
    db.flush()
    audit.record(db, ctx, "skill.sync", "skill_sync", rec.id,
                 diff={"source_commit": [None, commit], "counts": [None, counts]})
    db.commit()
    return success_response({"sync": {"id": rec.id, "source_repo": repo, "source_commit": commit, "counts": counts,
                                      "details": [d for d in details if d["result"] != "unchanged"]}})


@router.get("/oadev/skill-syncs")
def list_syncs(network: str = Query(...), limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    rows = db.execute(select(Sync).where(Sync.workspace_id == ctx.workspace.id).order_by(Sync.created_at.desc())
                      .limit(limit)).scalars().all()
    return success_response({"syncs": [{"id": r.id, "source_repo": r.source_repo, "source_commit": r.source_commit,
                                        "actor": r.actor, "counts": r.counts, "details": r.details,
                                        "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]})


# ---------------------------------------------------------------------------
# Bindings (owner actions of the project)
# ---------------------------------------------------------------------------

@router.post("/oadev/skill-bindings")
def bind_skill(body: BindingBody, db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, body.project_id)
    if err:
        return err
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, "Binding skills to a project is an owner action")
    s = db.get(Skill, body.skill_id) if _is_uuid(body.skill_id) else None
    if s is None or str(s.workspace_id) != ctx.wid:
        return json_response(ResponseCode.NOT_FOUND, "Skill not found")
    if s.status != "active":
        return json_response(ResponseCode.CONFLICT, "The skill is archived")
    if body.phase and body.phase not in PHASES:
        return json_response(ResponseCode.BAD_REQUEST, f"phase must be one of {', '.join(PHASES)}")
    if body.member_id:
        m = db.get(ProjectMember, body.member_id) if _is_uuid(body.member_id) else None
        if m is None or m.project_id != project.id:
            return json_response(ResponseCode.BAD_REQUEST, "member_id is not a member of this project")
    if body.pinned_version is not None and _current(db, s, body.pinned_version) is None:
        return json_response(ResponseCode.BAD_REQUEST, "pinned_version does not exist")
    dup = db.execute(select(Binding.id).where(Binding.project_id == project.id, Binding.skill_id == s.id,
                                              Binding.phase.is_(None) if not body.phase else Binding.phase == body.phase,
                                              Binding.member_id.is_(None) if not body.member_id
                                              else Binding.member_id == body.member_id)).first()
    if dup:
        return json_response(ResponseCode.CONFLICT, "This skill is already bound here")
    b = Binding(workspace_id=ctx.workspace.id, skill_id=s.id, project_id=project.id, phase=body.phase or None,
                member_id=body.member_id or None, pinned_seq=body.pinned_version, note=wi.clean_note(body.note),
                created_by=ctx.viewer.label)
    db.add(b)
    db.flush()
    audit.record(db, ctx, "skill.bind", "skill_binding", b.id, project_id=project.id,
                 diff=audit.created({"skill": s.source_path, "phase": b.phase, "member_id": b.member_id,
                                     "pinned_version": b.pinned_seq}))
    db.commit()
    return success_response({"binding": _bout(db, b)})


@router.delete("/oadev/skill-bindings/{bid}")
def unbind_skill(bid: str, network: str = Query(...), db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    b = db.get(Binding, bid) if _is_uuid(bid) else None
    project = _get_project(db, ctx, b.project_id) if b is not None else None
    if b is None or project is None:
        return json_response(ResponseCode.NOT_FOUND, "Binding not found")
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, "Unbinding skills is an owner action")
    out = _bout(db, b)
    db.delete(b)
    audit.record(db, ctx, "skill.unbind", "skill_binding", bid, project_id=project.id,
                 diff=audit.removed({"skill": out["source_path"], "phase": out["phase"], "member_id": out["member_id"]}))
    db.commit()
    return success_response({"binding": out})
