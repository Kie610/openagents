"""One search over documents and knowledge (OAdev fork, UI U6 §5; plan §2 B1).

    GET /v1/oadev/search?network=&q=&project=<id>&kinds=doc,knowledge&limit=

B1 keeps the document registry (versions, the canonical copy) and knowledge
(upstream's workspace knowledge base, the place experience lands) apart, but
searching and referencing them is one path, and every hit says which kind it is.

- documents go through docsearch.search_docs() — the one document search; with
  project= the project's documents and the shared ones, otherwise all visible
- knowledge goes through upstream's filter_knowledge() — the same visibility as
  GET /v1/knowledge; it matches title, slug, description and folder (bodies live
  in storage; full-text over them is a later step, through the same entry point)

Read only. Who may search is who may list documents (a workspace viewer or a
token caller); knowledge hits are then filtered per entry.
"""

from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import KnowledgeEntry
from app.oadev.docsearch import ALL_PROJECTS, search_docs
from app.oadev.models import Project
from app.oadev.projects_router import _get_project, _load_view, _token_caller, router
from app.response import ResponseCode, json_response, success_response

KINDS = ("doc", "knowledge")
MAX_LIMIT = 50


def _norm(s: Optional[str]) -> str:
    return (s or "").casefold()


def _rank(title: str, q: str) -> int:
    t = _norm(title)
    return 0 if t.startswith(q) else 1


def _iso(v):
    return v.isoformat() if v else None


def knowledge_hits(db: Session, workspace, viewer, q: str, limit: int) -> list:
    from app.services.access_model import filter_knowledge
    words = [w for w in _norm(q).split() if w]
    rows = db.execute(select(KnowledgeEntry).where(KnowledgeEntry.workspace_id == str(workspace.id),
                                                   KnowledgeEntry.status == "active")
                      .order_by(KnowledgeEntry.updated_at.desc())).scalars().all()

    def hay(e):
        return " ".join(_norm(x) for x in (e.title, e.slug, e.description, e.folder_path))

    matched = [e for e in rows if all(w in hay(e) for w in words)]
    visible = filter_knowledge(db, str(workspace.id), viewer, matched) if not viewer.machine else matched
    return [{"kind": "knowledge", "id": e.id, "title": e.title, "where": e.folder_path or "",
             "snippet": (e.description or "")[:160] or None, "slug": e.slug, "updated_at": _iso(e.updated_at)}
            for e in visible[:limit]]


@router.get("/oadev/search")
def unified_search(network: str = Query(...), q: str = Query(...), project: Optional[str] = Query(None),
                   kinds: Optional[str] = Query(None), limit: int = Query(20, ge=1, le=MAX_LIMIT),
                   db: Session = Depends(get_db), x_workspace_token: Optional[str] = Header(None),
                   authorization: Optional[str] = Header(None), x_agent_name: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    want = set((kinds or "doc,knowledge").split(","))
    if not want or not want <= set(KINDS):
        return json_response(ResponseCode.BAD_REQUEST, f"kinds must be a subset of {', '.join(KINDS)}")
    q = (q or "").strip()
    if len(q) < 2:
        return json_response(ResponseCode.BAD_REQUEST, "q needs at least 2 characters")
    shared_ok = _token_caller(ctx) or role_at_least(ctx.role, "member")
    hits: list = []
    counts = {k: 0 for k in KINDS}

    if "doc" in want:
        if project:
            p = _get_project(db, ctx, project)
            if p is None:
                return json_response(ResponseCode.NOT_FOUND, "Project not found")
            scopes = [p.id] + ([None] if shared_ok else [])
        else:
            scopes = [ALL_PROJECTS]
        found = []
        for scope in scopes:
            found += search_docs(db, ctx.workspace.id, q, project_id=scope, limit=limit)[0]
        if not shared_ok:
            found = [h for h in found if h.doc.project_id is not None]
        names = {}
        for h in found:
            pid = h.doc.project_id
            if pid and pid not in names:
                pr = db.get(Project, pid)
                names[pid] = pr.name if pr else ""
            hits.append({"kind": "doc", "id": h.doc.id, "title": h.doc.title, "where": names.get(pid) if pid else None,
                         "shared": pid is None, "project_id": pid, "snippet": h.snippet,
                         "slug": h.doc.slug, "updated_at": _iso(h.doc.updated_at)})
        counts["doc"] = len(found)

    if "knowledge" in want:
        from app.services.visibility import resolve_viewer
        viewer = resolve_viewer(db, ctx.workspace, x_workspace_token, authorization, agent_name=x_agent_name or None)
        k = knowledge_hits(db, ctx.workspace, viewer, q, limit)
        counts["knowledge"] = len(k)
        hits += k

    nq = _norm(q)
    order = {k: i for i, k in enumerate(KINDS)}
    hits.sort(key=lambda h: (order[h["kind"]], _rank(h["title"], nq), _norm(h["title"])))
    return success_response({"hits": hits, "counts": counts})
