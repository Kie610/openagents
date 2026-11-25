"""Document search (OAdev fork, prototype 5).

Every document search goes through search_docs(); routers never build the
query themselves. Prototype 5 is substring matching only (decision D4):
ILIKE over the title, the tags and the *current* version's body. The seam
for semantic search later is this one function: it can merge embedding
neighbours (a future doc_chunks table keyed by doc_id/version/content_hash)
into the same Hit list without the API or its callers changing.

Defaults: superseded and archived documents are left out, so a stale
instruction does not surface as if it were current.
"""

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from app.oadev.models import Doc, DocVersion

SNIPPET = 160
ALL_PROJECTS = object()  # project_id sentinel: no project filter


@dataclass
class Hit:
    doc: Doc
    version: DocVersion
    snippet: Optional[str]
    matched: list


def _escape(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(body: str, q: Optional[str]) -> Optional[str]:
    if not q:
        return None
    i = body.lower().find(q.lower())
    if i < 0:
        return None
    start = max(0, i - SNIPPET // 3)
    s = body[start:start + SNIPPET].replace("\n", " ")
    return ("…" if start else "") + s + ("…" if start + SNIPPET < len(body) else "")


def search_docs(
    db: Session,
    workspace_id: str,
    q: Optional[str] = None,
    *,
    project_id=ALL_PROJECTS,  # a project id, None (shared docs only) or ALL_PROJECTS
    kind: Optional[str] = None,
    include_superseded: bool = False,
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
):
    """→ (hits, total). Hits carry the current version row; bodies stay out of
    list responses (the caller decides what to serialize)."""
    cond = [Doc.workspace_id == workspace_id]
    if project_id is None:
        cond.append(Doc.project_id.is_(None))
    elif project_id is not ALL_PROJECTS:
        cond.append(Doc.project_id == project_id)
    if kind:
        cond.append(Doc.kind == kind)
    if not include_superseded:
        cond.append(Doc.superseded_by.is_(None))
    if not include_archived:
        cond.append(Doc.status == "active")
    q = (q or "").strip() or None
    if q:
        pat = f"%{_escape(q)}%"
        cond.append(or_(
            Doc.title.ilike(pat, escape="\\"),
            Doc.slug.ilike(pat, escape="\\"),
            cast(Doc.tags, String).ilike(pat, escape="\\"),
            DocVersion.body.ilike(pat, escape="\\"),
        ))
    base = select(Doc, DocVersion).join(
        DocVersion, and_(DocVersion.doc_id == Doc.id, DocVersion.version == Doc.current_version)
    ).where(*cond)
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(base.order_by(Doc.updated_at.desc(), Doc.id).limit(limit).offset(offset)).all()
    hits = []
    for doc, ver in rows:
        matched = []
        if q:
            ql = q.lower()
            if ql in (doc.title or "").lower():
                matched.append("title")
            if ql in (doc.slug or "").lower():
                matched.append("slug")
            if any(ql in str(t).lower() for t in (doc.tags or [])):
                matched.append("tags")
            if ql in ver.body.lower():
                matched.append("body")
        hits.append(Hit(doc=doc, version=ver, snippet=_snippet(ver.body, q), matched=matched))
    return hits, total
