"""Document registry API (OAdev fork, prototype 5: T10 foundation).

Registered on the projects router (imported at the bottom of
projects_router.py), so main.py needs no new line.

    POST   /v1/projects/{id}/docs {network, kind, title, body, slug?, tags?, format?, note?}
    GET    /v1/projects/{id}/docs?network=&kind=&q=&include_superseded=&include_archived=&limit=&offset=
    POST   /v1/oadev/docs {network, project_id?, kind, title, body, ...}     (project_id omitted = shared doc)
    GET    /v1/oadev/docs?network=&q=&project=<id|none>&kind=&include_superseded=&include_archived=&limit=&offset=
    GET    /v1/oadev/docs/{doc}?network=&known_version=       resolve (doc = id or slug)
    PUT    /v1/oadev/docs/{doc} {network, expected_version, title?, body?, kind?, tags?, slug?, format?, note?}
    DELETE /v1/oadev/docs/{doc}?network=                      archive (logical delete)
    GET    /v1/oadev/docs/{doc}/versions?network=
    GET    /v1/oadev/docs/{doc}/versions/{n}?network=
    POST   /v1/oadev/docs/{doc}/supersede {network, superseded_by}   (null clears)
    GET    /v1/oadev/docs/{doc}/referrers?network=
    POST   /v1/oadev/doc-references {network, from_kind, from_id, to_doc, relation?, pinned_version?, note?}
    GET    /v1/oadev/doc-references?network=&from_kind=&from_id=
    DELETE /v1/oadev/doc-references/{ref_id}?network=

The body is kept here (decision D2): the current body is the doc_versions
row at current_version, and PUT is the only path that changes it, so every
change leaves a version. PUT needs expected_version and is a conditional
UPDATE on it (409 when stale). A PUT whose title and body hash are unchanged
adds no version.

Rights (decisions D1 and Q2):

    project doc, view                  workspace viewer+ or a token caller (as projects)
    project reference doc, edit        project edit right (owner, admin, token caller)
    project instruction doc, create/edit   owner action (signed-in owner/admin, or bit)
    project doc, supersede / archive   owner action
    shared doc (no project), view      workspace member+ or a token caller
    shared doc, create/edit/supersede/archive   signed-in workspace admin, or bit
    references, create / delete        member+ or a token caller who can see both ends
"""

import hashlib
import re
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.oadev import audit, docrefs
from app.oadev import workitems as wi
from app.oadev.docsearch import ALL_PROJECTS, search_docs
from app.oadev.models import (
    DOC_FORMATS, DOC_KINDS, REF_FROM_KINDS, Doc, DocReference, DocVersion, Project, _now,
)
from app.oadev.projects_router import (
    _can_create, _can_edit, _channel_by_name, _get_project, _is_uuid, _load_project, _load_view, _token_caller,
    _visible_channel, router,
)
from app.response import ResponseCode, json_response, success_response
from app.routers.sharing import _Ctx

MAX_TITLE = 200
MAX_BODY = 1024 * 1024  # bytes, same cap as Knowledge
MAX_TAGS, MAX_TAG = 20, 50
MAX_NOTE = 2000
DEFAULT_LIMIT, MAX_LIMIT = 50, 200
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
SHARED_HINT = "Only a signed-in workspace admin (or the proxy agent) can change shared documents"


class DocCreate(BaseModel):
    network: str
    kind: str
    title: str
    body: str
    slug: Optional[str] = None
    tags: Optional[List[str]] = None
    format: Optional[str] = None
    note: Optional[str] = None
    project_id: Optional[str] = None  # only for POST /v1/oadev/docs


class DocUpdate(BaseModel):
    network: str
    expected_version: int
    title: Optional[str] = None
    body: Optional[str] = None
    kind: Optional[str] = None
    tags: Optional[List[str]] = None
    slug: Optional[str] = None  # "" clears
    format: Optional[str] = None
    note: Optional[str] = None


class Supersede(BaseModel):
    network: str
    superseded_by: Optional[str] = None  # doc id or slug; null clears


class RefCreate(BaseModel):
    network: str
    from_kind: str
    from_id: str
    to_doc: str  # doc id or slug
    relation: Optional[str] = "reference"
    pinned_version: Optional[int] = None
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Rights
# ---------------------------------------------------------------------------

def _shared_manager(ctx: _Ctx) -> bool:
    v = ctx.viewer
    if v.is_agent:
        return v.agent_name in wi.proxy_agents()
    return wi.is_person(ctx) and role_at_least(ctx.role, "admin")


def _can_view_doc(ctx: _Ctx, doc: Doc) -> bool:
    if doc.project_id is None:
        return _token_caller(ctx) or role_at_least(ctx.role, "member")
    return True  # project docs: _load_view already required viewer+ or a token


def _can_manage_doc(db: Session, ctx: _Ctx, doc_project: Optional[Project]) -> bool:
    if doc_project is None:
        return _shared_manager(ctx)
    return wi.can_manage(db, ctx, doc_project)


def _can_edit_doc(db: Session, ctx: _Ctx, project: Optional[Project], kinds) -> bool:
    if project is None:
        return _shared_manager(ctx)
    if "instruction" in kinds:
        return wi.can_manage(db, ctx, project)
    return _can_edit(db, ctx, project)


# ---------------------------------------------------------------------------
# Validation and lookups
# ---------------------------------------------------------------------------

def _hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _clean_title(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v if v and len(v) <= MAX_TITLE else None


def _clean_note(value: Optional[str]) -> Optional[str]:
    v = (value or "").strip()
    return v[:MAX_NOTE] or None


def _clean_tags(tags) -> Optional[list]:
    out = []
    for t in tags or []:
        t = str(t).strip()
        if not t or len(t) > MAX_TAG:
            return None
        if t not in out:
            out.append(t)
    return out if len(out) <= MAX_TAGS else None


def _check_body(body: Optional[str]):
    if body is None:
        return json_response(ResponseCode.BAD_REQUEST, "body is required")
    if len(body.encode("utf-8")) > MAX_BODY:
        return json_response(ResponseCode.BAD_REQUEST, f"body too large (max {MAX_BODY // 1024}KB)")
    return None


def _check_slug(db: Session, ctx: _Ctx, slug: str, exclude_id: Optional[str] = None):
    if not _SLUG.match(slug) or _is_uuid(slug):
        return json_response(ResponseCode.BAD_REQUEST,
                             "slug: lowercase letters, digits, '.', '_', '-' (max 100), not a UUID")
    q = select(Doc.id).where(Doc.workspace_id == ctx.workspace.id, Doc.slug == slug)
    if exclude_id:
        q = q.where(Doc.id != exclude_id)
    if db.execute(q).first():
        return json_response(ResponseCode.CONFLICT, "Another document already uses this slug")
    return None


def _find_doc(db: Session, ctx: _Ctx, ref: Optional[str]) -> Optional[Doc]:
    """By id, or by slug (the alias)."""
    ref = (ref or "").strip()
    if not ref:
        return None
    col = Doc.id if _is_uuid(ref) else Doc.slug
    return db.execute(select(Doc).where(col == ref, Doc.workspace_id == ctx.workspace.id)).scalar_one_or_none()


def _version(db: Session, doc: Doc, n: Optional[int] = None) -> Optional[DocVersion]:
    return db.get(DocVersion, {"doc_id": doc.id, "version": n or doc.current_version})


def _load_doc(db, network, token, authorization, ref):
    """→ (ctx, doc, project_or_None, err)."""
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, None, err
    doc = _find_doc(db, ctx, ref)
    if doc is None or not _can_view_doc(ctx, doc):
        return None, None, None, json_response(ResponseCode.NOT_FOUND, "Document not found")
    project = db.get(Project, doc.project_id) if doc.project_id else None
    return ctx, doc, project, None


def _limits(limit: Optional[int], offset: Optional[int]):
    lim = DEFAULT_LIMIT if limit is None else max(1, min(int(limit), MAX_LIMIT))
    return lim, max(0, int(offset or 0))


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _brief_doc(db: Session, doc_id: Optional[str]) -> Optional[dict]:
    d = db.get(Doc, doc_id) if doc_id else None
    return d and {"id": d.id, "title": d.title, "slug": d.slug, "status": d.status,
                  "current_version": d.current_version}


def _latest(db: Session, doc: Doc) -> Optional[dict]:
    """End of the supersede chain (bounded; cycles are refused on write)."""
    cur, seen = doc, {doc.id}
    for _ in range(50):
        if not cur.superseded_by:
            break
        nxt = db.get(Doc, cur.superseded_by)
        if nxt is None or nxt.id in seen:
            break
        seen.add(nxt.id)
        cur = nxt
    return None if cur.id == doc.id else _brief_doc(db, cur.id)


def _meta(db: Session, ctx: _Ctx, doc: Doc, ver: Optional[DocVersion], project: Optional[Project]) -> dict:
    return {
        "id": doc.id,
        "project": {"id": project.id, "name": project.name} if project else None,
        "shared": doc.project_id is None,
        "kind": doc.kind,
        "title": doc.title,
        "slug": doc.slug,
        "status": doc.status,
        "format": doc.format,
        "tags": doc.tags or [],
        "current_version": doc.current_version,
        "is_current": doc.status == "active" and doc.superseded_by is None,
        "superseded_by": _brief_doc(db, doc.superseded_by),
        "latest": _latest(db, doc) if doc.superseded_by else None,
        "superseded_at": wi.iso(doc.superseded_at),
        "superseded_by_actor": doc.superseded_by_actor,
        "source": ({"kind": doc.source_kind, "id": doc.source_id, "hash": doc.source_hash}
                   if doc.source_kind else None),
        "content_hash": ver.content_hash if ver else None,
        "content_size": ver.content_size if ver else None,
        "created_by": doc.created_by,
        "created_at": wi.iso(doc.created_at),
        "updated_by": doc.updated_by,
        "updated_at": wi.iso(doc.updated_at),
        "can_edit": _can_edit_doc(db, ctx, project, {doc.kind}),
        "can_manage": _can_manage_doc(db, ctx, project),
    }


def _version_meta(v: DocVersion) -> dict:
    return {"version": v.version, "title": v.title, "content_hash": v.content_hash, "content_size": v.content_size,
            "note": v.note, "created_by": v.created_by, "created_at": wi.iso(v.created_at)}


def _resolved(db: Session, ctx: _Ctx, doc: Doc, project: Optional[Project]) -> dict:
    ver = _version(db, doc)
    return {"doc": _meta(db, ctx, doc, ver, project), "version": _version_meta(ver), "body": ver.body}


def _hits_response(db: Session, ctx: _Ctx, hits, total, limit, offset) -> dict:
    projects = {}
    out = []
    for h in hits:
        pid = h.doc.project_id
        if pid and pid not in projects:
            projects[pid] = db.get(Project, pid)
        item = _meta(db, ctx, h.doc, h.version, projects.get(pid) if pid else None)
        if h.snippet is not None or h.matched:
            item["match"] = {"fields": h.matched, "snippet": h.snippet}
        out.append(item)
    return {"docs": out, "total": total, "limit": limit, "offset": offset}


# ---------------------------------------------------------------------------
# Create / list / search
# ---------------------------------------------------------------------------

def new_doc(db: Session, *, workspace_id, project_id, kind: str, title: str, body: str, actor: str,
            slug=None, fmt: str = "markdown", tags=None, note=None, source=None) -> Doc:
    """A document and its first version (no commit). The only place, with PUT,
    that writes doc_versions (the prototype-5 invariant); templates (prototype
    10) copy documents through here. source = (kind, id, hash) of a copy."""
    doc = Doc(workspace_id=workspace_id, project_id=project_id, kind=kind, title=title, slug=slug, format=fmt,
              tags=tags or [], current_version=1, created_by=actor, updated_by=actor)
    if source:
        doc.source_kind, doc.source_id, doc.source_hash = source
    db.add(doc)
    db.flush()
    db.add(DocVersion(doc_id=doc.id, version=1, title=title, body=body, content_hash=_hash(body),
                      content_size=len(body.encode("utf-8")), note=note, created_by=actor))
    return doc


def _create(db: Session, ctx: _Ctx, project: Optional[Project], body: DocCreate):
    if body.kind not in DOC_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"kind must be one of {', '.join(DOC_KINDS)}")
    if not _can_edit_doc(db, ctx, project, {body.kind}):
        msg = SHARED_HINT if project is None else (
            wi.MANAGE_HINT if body.kind == "instruction" else
            "Only a project owner or workspace admin can add documents to this project")
        return json_response(ResponseCode.FORBIDDEN, msg)
    title = _clean_title(body.title)
    if not title:
        return json_response(ResponseCode.BAD_REQUEST, f"title is required (max {MAX_TITLE} chars)")
    err = _check_body(body.body)
    if err:
        return err
    fmt = body.format or "markdown"
    if fmt not in DOC_FORMATS:
        return json_response(ResponseCode.BAD_REQUEST, f"format must be one of {', '.join(DOC_FORMATS)}")
    tags = _clean_tags(body.tags)
    if tags is None:
        return json_response(ResponseCode.BAD_REQUEST, f"tags: up to {MAX_TAGS}, each 1-{MAX_TAG} chars")
    slug = (body.slug or "").strip() or None
    if slug:
        err = _check_slug(db, ctx, slug)
        if err:
            return err
    actor = ctx.viewer.label
    doc = new_doc(db, workspace_id=ctx.workspace.id, project_id=project.id if project else None, kind=body.kind,
                  title=title, body=body.body, slug=slug, fmt=fmt, tags=tags, note=_clean_note(body.note), actor=actor)
    audit.record(db, ctx, "doc.create", "doc", doc.id, project_id=doc.project_id, reason=_clean_note(body.note),
                 diff=audit.created({"kind": doc.kind, "title": title, "slug": slug, "tags": tags or None,
                                     "format": fmt, "version": 1}))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Another document already uses this slug")
    return success_response(_resolved(db, ctx, doc, project))


@router.post("/projects/{project_id}/docs")
def create_project_doc(
    project_id: str,
    body: DocCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return _create(db, ctx, project, body)


@router.post("/oadev/docs")
def create_doc(
    body: DocCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    project = None
    if body.project_id:
        project = _get_project(db, ctx, body.project_id)
        if project is None:
            return json_response(ResponseCode.NOT_FOUND, "Project not found")
    return _create(db, ctx, project, body)


def _bool(v: Optional[str]) -> bool:
    return str(v).lower() in ("1", "true", "yes")


@router.get("/projects/{project_id}/docs")
def list_project_docs(
    project_id: str,
    network: str = Query(...),
    kind: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    include_superseded: Optional[str] = Query("true"),
    include_archived: Optional[str] = Query(None),
    limit: Optional[int] = Query(None),
    offset: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """The project's register: superseded docs are listed (flagged) by default."""
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if kind and kind not in DOC_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"kind must be one of {', '.join(DOC_KINDS)}")
    lim, off = _limits(limit, offset)
    hits, total = search_docs(db, ctx.workspace.id, q, project_id=project.id, kind=kind,
                              include_superseded=_bool(include_superseded),
                              include_archived=_bool(include_archived), limit=lim, offset=off)
    return success_response(_hits_response(db, ctx, hits, total, lim, off))


@router.get("/oadev/docs")
def search_docs_route(
    network: str = Query(...),
    q: Optional[str] = Query(None),
    project: Optional[str] = Query(None),  # project id | "none" (shared only) | omitted (all)
    kind: Optional[str] = Query(None),
    include_superseded: Optional[str] = Query(None),
    include_archived: Optional[str] = Query(None),
    limit: Optional[int] = Query(None),
    offset: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Search across the workspace. Default: current docs only (not superseded, not archived)."""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if kind and kind not in DOC_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"kind must be one of {', '.join(DOC_KINDS)}")
    shared_ok = _token_caller(ctx) or role_at_least(ctx.role, "member")
    if project == "none":
        if not shared_ok:
            return success_response({"docs": [], "total": 0, "limit": 0, "offset": 0})
        scope = None
    elif project:
        p = _get_project(db, ctx, project)
        if p is None:
            return json_response(ResponseCode.NOT_FOUND, "Project not found")
        scope = p.id
    else:
        scope = ALL_PROJECTS
    lim, off = _limits(limit, offset)
    hits, total = search_docs(db, ctx.workspace.id, q, project_id=scope, kind=kind,
                              include_superseded=_bool(include_superseded),
                              include_archived=_bool(include_archived), limit=lim, offset=off)
    if not shared_ok and scope is ALL_PROJECTS:
        # viewers do not see shared docs; drop them (rare: shared docs are few)
        hits = [h for h in hits if h.doc.project_id is not None]
    return success_response(_hits_response(db, ctx, hits, total if shared_ok else len(hits), lim, off))


# ---------------------------------------------------------------------------
# Resolve / update / archive / versions / supersede
# ---------------------------------------------------------------------------

@router.get("/oadev/docs/{doc_ref}")
def resolve_doc(
    doc_ref: str,
    network: str = Query(...),
    known_version: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """id or slug → current body + metadata. With known_version equal to the
    current one, the body is left out and `unchanged` is true."""
    ctx, doc, project, err = _load_doc(db, network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    if known_version is not None and known_version == doc.current_version:
        return success_response({"doc": _meta(db, ctx, doc, _version(db, doc), project), "unchanged": True})
    data = _resolved(db, ctx, doc, project)
    data["unchanged"] = False
    return success_response(data)


@router.put("/oadev/docs/{doc_ref}")
def update_doc(
    doc_ref: str,
    body: DocUpdate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, doc, project, err = _load_doc(db, body.network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    fields = body.model_fields_set
    new_kind = body.kind if "kind" in fields and body.kind is not None else doc.kind
    if new_kind not in DOC_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"kind must be one of {', '.join(DOC_KINDS)}")
    if not _can_edit_doc(db, ctx, project, {doc.kind, new_kind}):
        msg = SHARED_HINT if project is None else (
            wi.MANAGE_HINT if "instruction" in (doc.kind, new_kind) else
            "Only a project owner or workspace admin can change this document")
        return json_response(ResponseCode.FORBIDDEN, msg)
    if doc.status != "active":
        return json_response(ResponseCode.CONFLICT, "This document is archived")
    stale = {"current_version": doc.current_version}
    if body.expected_version != doc.current_version:
        return json_response(ResponseCode.CONFLICT,
                             f"expected_version {body.expected_version} is stale; current is {doc.current_version}",
                             data=stale)
    cur = _version(db, doc)
    title = cur.title
    if "title" in fields and body.title is not None:
        title = _clean_title(body.title)
        if not title:
            return json_response(ResponseCode.BAD_REQUEST, f"title is required (max {MAX_TITLE} chars)")
    text_ = cur.body
    if "body" in fields and body.body is not None:
        err = _check_body(body.body)
        if err:
            return err
        text_ = body.body
    values = {}
    if new_kind != doc.kind:
        values["kind"] = new_kind
    if "tags" in fields:
        tags = _clean_tags(body.tags)
        if tags is None:
            return json_response(ResponseCode.BAD_REQUEST, f"tags: up to {MAX_TAGS}, each 1-{MAX_TAG} chars")
        if tags != (doc.tags or []):
            values["tags"] = tags
    if "format" in fields and body.format is not None and body.format != doc.format:
        if body.format not in DOC_FORMATS:
            return json_response(ResponseCode.BAD_REQUEST, f"format must be one of {', '.join(DOC_FORMATS)}")
        values["format"] = body.format
    if "slug" in fields:
        slug = (body.slug or "").strip() or None
        if slug and slug != doc.slug:
            err = _check_slug(db, ctx, slug, exclude_id=doc.id)
            if err:
                return err
        if slug != doc.slug:
            values["slug"] = slug
    new_hash = _hash(text_)
    new_version = title != cur.title or new_hash != cur.content_hash
    if not new_version and not values:
        data = _resolved(db, ctx, doc, project)
        data["changed"] = False
        return success_response(data)
    n = doc.current_version
    actor = ctx.viewer.label
    diff = audit.changes({k: getattr(doc, k) for k in values}, values)
    if new_version:
        diff["version"] = [n, n + 1]  # bodies stay in doc_versions, never copied here
        if title != cur.title:
            diff["title"] = [cur.title, title]
    values.update(updated_by=actor, updated_at=_now())
    if new_version:
        values.update(current_version=n + 1, title=title)
    # Conditional on the version we checked: a concurrent writer makes this 0 rows.
    res = db.execute(update(Doc).where(Doc.id == doc.id, Doc.current_version == n, Doc.status == "active")
                     .values(**values).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        db.refresh(doc)
        return json_response(ResponseCode.CONFLICT, "The document changed meanwhile; reload and retry",
                             data={"current_version": doc.current_version})
    if new_version:
        db.add(DocVersion(doc_id=doc.id, version=n + 1, title=title, body=text_, content_hash=new_hash,
                          content_size=len(text_.encode("utf-8")), note=_clean_note(body.note), created_by=actor))
    audit.record(db, ctx, "doc.update", "doc", doc.id, project_id=doc.project_id, diff=diff,
                 reason=_clean_note(body.note))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        db.refresh(doc)
        return json_response(ResponseCode.CONFLICT, "The document changed meanwhile; reload and retry",
                             data={"current_version": doc.current_version})
    db.refresh(doc)
    data = _resolved(db, ctx, doc, project)
    data["changed"] = True
    return success_response(data)


@router.delete("/oadev/docs/{doc_ref}")
def archive_doc(
    doc_ref: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Logical delete (owner action). Versions stay; references *to* it stay
    (referrers still resolve and see it archived); references *from* it go."""
    ctx, doc, project, err = _load_doc(db, network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    if not _can_manage_doc(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, SHARED_HINT if project is None else wi.MANAGE_HINT)
    if doc.status != "archived":
        audit.record(db, ctx, "doc.archive", "doc", doc.id, project_id=doc.project_id,
                     diff={"status": [doc.status, "archived"]})
        doc.status = "archived"
        doc.updated_by = ctx.viewer.label
        doc.updated_at = _now()
        docrefs.drop_references(db, ctx, "doc", doc.id, doc.project_id)
        db.commit()
    return success_response({"doc": _meta(db, ctx, doc, _version(db, doc), project)})


@router.get("/oadev/docs/{doc_ref}/versions")
def list_versions(
    doc_ref: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, doc, project, err = _load_doc(db, network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    rows = db.execute(select(DocVersion).where(DocVersion.doc_id == doc.id)
                      .order_by(DocVersion.version.desc())).scalars().all()
    return success_response({"doc": _meta(db, ctx, doc, rows[0] if rows else None, project),
                             "versions": [_version_meta(v) for v in rows]})


@router.get("/oadev/docs/{doc_ref}/versions/{n}")
def get_version(
    doc_ref: str,
    n: int,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, doc, project, err = _load_doc(db, network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    v = _version(db, doc, n) if n >= 1 else None
    if v is None:
        return json_response(ResponseCode.NOT_FOUND, "Version not found")
    return success_response({"doc": _meta(db, ctx, doc, _version(db, doc), project), "version": _version_meta(v),
                             "body": v.body, "is_current_version": v.version == doc.current_version})


@router.post("/oadev/docs/{doc_ref}/supersede")
def supersede_doc(
    doc_ref: str,
    body: Supersede,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Record that another doc replaces this one (owner action); null clears it."""
    ctx, doc, project, err = _load_doc(db, body.network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    if not _can_manage_doc(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, SHARED_HINT if project is None else wi.MANAGE_HINT)
    old_successor = doc.superseded_by
    if body.superseded_by is None:
        doc.superseded_by = None
        doc.superseded_at = None
        doc.superseded_by_actor = None
    else:
        target = _find_doc(db, ctx, body.superseded_by)
        if target is None or not _can_view_doc(ctx, target):
            return json_response(ResponseCode.BAD_REQUEST, "Unknown replacement document")
        if target.id == doc.id:
            return json_response(ResponseCode.BAD_REQUEST, "A document cannot replace itself")
        if target.status != "active":
            return json_response(ResponseCode.BAD_REQUEST, "The replacement document is archived")
        cur, seen = target, set()
        while cur.superseded_by and cur.id not in seen:  # refuse cycles
            if cur.superseded_by == doc.id:
                return json_response(ResponseCode.BAD_REQUEST, "That would make a replacement cycle")
            seen.add(cur.id)
            cur = db.get(Doc, cur.superseded_by)
            if cur is None:
                break
        doc.superseded_by = target.id
        doc.superseded_at = _now()
        doc.superseded_by_actor = ctx.viewer.label
    if old_successor != doc.superseded_by:
        audit.record(db, ctx, "doc.supersede", "doc", doc.id, project_id=doc.project_id,
                     diff={"superseded_by": [old_successor, doc.superseded_by]})
    doc.updated_by = ctx.viewer.label
    doc.updated_at = _now()
    db.commit()
    return success_response({"doc": _meta(db, ctx, doc, _version(db, doc), project)})


# ---------------------------------------------------------------------------
# References
# ---------------------------------------------------------------------------

def _ref_out(db: Session, ctx: _Ctx, r: DocReference, *, with_from=False, with_to=False) -> dict:
    out = {"id": r.id, "from_kind": r.from_kind, "from_id": r.from_id, "to_doc_id": r.to_doc_id,
           "relation": r.relation, "pinned_version": r.pinned_version, "note": r.note,
           "created_by": r.created_by, "created_at": wi.iso(r.created_at)}
    if with_from:
        src = docrefs.resolve_from(db, ctx, r.from_kind, r.from_id)
        out["from"] = src
        out["missing"] = src is None
    if with_to:
        out["to"] = _brief_doc(db, r.to_doc_id)
        d = db.get(Doc, r.to_doc_id)
        out["to_is_current"] = bool(d and d.status == "active" and d.superseded_by is None)
    return out


def _can_reference(ctx: _Ctx) -> bool:
    return _can_create(ctx)  # member+ or a token caller


@router.post("/oadev/doc-references")
def create_reference(
    body: RefCreate,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _can_reference(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only workspace members can add references")
    if body.from_kind not in REF_FROM_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"from_kind must be one of {', '.join(REF_FROM_KINDS)}")
    relation = body.relation or "reference"
    if relation not in docrefs.RELATIONS:
        return json_response(ResponseCode.BAD_REQUEST, f"relation must be one of {', '.join(docrefs.RELATIONS)}")
    to = _find_doc(db, ctx, body.to_doc)
    if to is None or not _can_view_doc(ctx, to):
        return json_response(ResponseCode.BAD_REQUEST, "Unknown document")
    from_id = (body.from_id or "").strip()
    if body.from_kind == "channel" and not _is_uuid(from_id):
        ch = _channel_by_name(db, ctx, from_id)  # channels may be given by name
        if not _visible_channel(db, ctx, ch):
            return json_response(ResponseCode.BAD_REQUEST, "Unknown channel")
        from_id = ch.id
    if body.from_kind == "doc" and not _is_uuid(from_id):
        d = _find_doc(db, ctx, from_id)
        from_id = d.id if d else from_id
    src = docrefs.resolve_from(db, ctx, body.from_kind, from_id)
    if src is None or src.get("hidden"):
        return json_response(ResponseCode.BAD_REQUEST, f"Unknown {body.from_kind}")
    if body.from_kind == "doc" and src["id"] == to.id:
        return json_response(ResponseCode.BAD_REQUEST, "A document cannot reference itself")
    if body.pinned_version is not None and not (1 <= body.pinned_version <= to.current_version):
        return json_response(ResponseCode.BAD_REQUEST, f"pinned_version must be 1..{to.current_version}")
    exists = db.execute(select(DocReference).where(
        DocReference.from_kind == body.from_kind, DocReference.from_id == str(src["id"]),
        DocReference.to_doc_id == to.id, DocReference.relation == relation)).scalar_one_or_none()
    if exists is not None:
        return json_response(ResponseCode.CONFLICT, "This reference already exists",
                             data={"reference": _ref_out(db, ctx, exists)})
    r = DocReference(workspace_id=ctx.workspace.id, from_kind=body.from_kind, from_id=str(src["id"]),
                     to_doc_id=to.id, relation=relation, pinned_version=body.pinned_version,
                     note=_clean_note(body.note), created_by=ctx.viewer.label)
    db.add(r)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "This reference already exists")
    audit.record(db, ctx, "docref.create", "doc_reference", r.id, project_id=to.project_id,
                 diff=audit.created({"from_kind": r.from_kind, "from_id": r.from_id, "to_doc_id": to.id,
                                     "relation": relation, "pinned_version": r.pinned_version}))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "This reference already exists")
    return success_response({"reference": _ref_out(db, ctx, r, with_from=True, with_to=True)})


@router.get("/oadev/doc-references")
def list_references(
    network: str = Query(...),
    from_kind: str = Query(...),
    from_id: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """What does this item refer to?"""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if from_kind not in REF_FROM_KINDS:
        return json_response(ResponseCode.BAD_REQUEST, f"from_kind must be one of {', '.join(REF_FROM_KINDS)}")
    rows = db.execute(select(DocReference).where(
        DocReference.workspace_id == ctx.workspace.id, DocReference.from_kind == from_kind,
        DocReference.from_id == from_id).order_by(DocReference.created_at)).scalars().all()
    out = []
    for r in rows:
        d = db.get(Doc, r.to_doc_id)
        if d is not None and _can_view_doc(ctx, d):
            out.append(_ref_out(db, ctx, r, with_to=True))
    return success_response({"references": out})


@router.delete("/oadev/doc-references/{ref_id}")
def delete_reference(
    ref_id: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if not _can_reference(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only workspace members can remove references")
    r = db.get(DocReference, ref_id) if _is_uuid(ref_id) else None
    if r is None or str(r.workspace_id) != ctx.wid:
        return json_response(ResponseCode.NOT_FOUND, "Reference not found")
    to = db.get(Doc, r.to_doc_id)
    audit.record(db, ctx, "docref.delete", "doc_reference", r.id, project_id=to.project_id if to else None,
                 diff=audit.removed({"from_kind": r.from_kind, "from_id": r.from_id, "to_doc_id": r.to_doc_id,
                                     "relation": r.relation}))
    db.delete(r)
    db.commit()
    return success_response({"deleted": ref_id})


@router.get("/oadev/docs/{doc_ref}/referrers")
def referrers(
    doc_ref: str,
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Who refers to this doc (impact view). Vanished sources come back as
    `missing: true` instead of failing."""
    ctx, doc, project, err = _load_doc(db, network, x_workspace_token, authorization, doc_ref)
    if err:
        return err
    rows = db.execute(select(DocReference).where(DocReference.to_doc_id == doc.id)
                      .order_by(DocReference.created_at)).scalars().all()
    return success_response({"doc": _brief_doc(db, doc.id),
                             "referrers": [_ref_out(db, ctx, r, with_from=True) for r in rows]})
