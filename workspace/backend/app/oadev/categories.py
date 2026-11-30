"""Channel categories and the sidebar read (OAdev fork, prototype 13 §2 and the sidebar contract).

    GET    /v1/projects/{pid}/categories?network=
    POST   /v1/projects/{pid}/categories {network, name}                         project owner / admin
    PATCH  /v1/projects/{pid}/categories/{cid} {network, name}                   project owner / admin
    DELETE /v1/projects/{pid}/categories/{cid}?network=                          channels go back to uncategorized
    PUT    /v1/projects/{pid}/categories/order {network, categories: [{id, channels: [channel_id]}], uncategorized?: [channel_id]}
    PUT    /v1/projects/{pid}/channels/{channel_id}/category {network, category_id|null}
    POST   /v1/projects/{pid}/channels/new {network, title, category_id?}       project owner / admin (E2E 2026-11-27)
    GET    /v1/projects/{pid}/sidebar?network=
    GET    /v1/oadev/channel-index?network=          (every project's channel names, one call)

A category belongs to one project; the link is per (project, channel), since a
channel may be linked to several projects. No link = "uncategorized". The
order PUT sends the whole layout at once (two people reordering cannot clash
on positions); a channel left out of it becomes uncategorized. Threads never
take a category: they hang under their parent channel.

U18 (Kie 2026-11-29): the brief channel (the talk with the orchestrator) and the notification channel are also
returned as "pinned", the fixed section the screen shows on top and never arranges. The field is additive: the
channels stay where they were in categories / uncategorized, so API clients that look them up there (agents)
keep working; the screen leaves them out of the other sections. Nothing is stored: every project has it at once.
"""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel
from app.oadev import audit
from app.oadev.models import (
    Doc, OadevChannelCategory as Cat, OadevChannelCategoryLink as CatLink, OadevThreadLink, Project, ProjectChannel,
    ProjectMember, ProjectTask, _now,
)
from app.oadev.projects_router import _is_uuid, _load_project, router
from app.response import ResponseCode, json_response, success_response

TASK_CATEGORY = "タスク"
MAX_NAME = 60
OPEN = ("requested", "accepted", "in_progress")


class CatBody(BaseModel):
    network: str
    name: Optional[str] = None


class OrderEntry(BaseModel):
    id: str
    channels: List[str] = []


class OrderBody(BaseModel):
    network: str
    categories: List[OrderEntry]
    # U16 (k018): the uncategorized channels top to bottom; left out = their order is kept as it was
    uncategorized: Optional[List[str]] = None


class NewChannelBody(BaseModel):
    network: str
    title: Optional[str] = None
    category_id: Optional[str] = None


class MoveBody(BaseModel):
    network: str
    category_id: Optional[str] = None


def _name(v) -> Optional[str]:
    v = " ".join(str(v or "").split())[:MAX_NAME]
    return v or None


def _cat(db, project, cid) -> Optional[Cat]:
    c = db.get(Cat, cid) if _is_uuid(cid) else None
    return c if c is not None and c.project_id == project.id else None


def _project_channel_ids(db, project) -> list:
    return list(db.execute(select(ProjectChannel.channel_id).where(ProjectChannel.project_id == project.id)).scalars())


def _thread_ids(db, ids) -> set:
    if not ids:
        return set()
    return set(db.execute(select(OadevThreadLink.channel_id).where(OadevThreadLink.channel_id.in_(ids))).scalars())


def ensure_category(db, ctx_or_none, project: Project, name: str = TASK_CATEGORY) -> Cat:
    """The project's category by name, created at the end if missing (used for task channels)."""
    c = db.execute(select(Cat).where(Cat.project_id == project.id, Cat.name == name)).scalar_one_or_none()
    if c is None:
        last = db.execute(select(func.max(Cat.position)).where(Cat.project_id == project.id)).scalar() or 0
        c = Cat(workspace_id=project.workspace_id, project_id=project.id, name=name, position=last + 1,
                created_by=ctx_or_none.viewer.label if ctx_or_none else "system")
        db.add(c)
        db.flush()
    return c


def place(db, project: Project, channel_id: str, category: Optional[Cat]) -> None:
    db.execute(delete(CatLink).where(CatLink.project_id == project.id, CatLink.channel_id == channel_id)
               .execution_options(synchronize_session=False))
    if category is not None:
        last = db.execute(select(func.max(CatLink.position)).where(CatLink.category_id == category.id)).scalar() or 0
        db.add(CatLink(project_id=project.id, channel_id=channel_id, category_id=category.id, position=last + 1))


def _out(c: Cat) -> dict:
    return {"id": c.id, "name": c.name, "position": c.position}


@router.get("/projects/{project_id}/categories")
def list_categories(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    rows = db.execute(select(Cat).where(Cat.project_id == project.id).order_by(Cat.position, Cat.name)).scalars()
    return success_response({"categories": [_out(c) for c in rows]})


@router.post("/projects/{project_id}/categories")
def create_category(project_id: str, body: CatBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    name = _name(body.name)
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {MAX_NAME})")
    last = db.execute(select(func.max(Cat.position)).where(Cat.project_id == project.id)).scalar() or 0
    c = Cat(workspace_id=project.workspace_id, project_id=project.id, name=name, position=last + 1, created_by=ctx.viewer.label)
    db.add(c)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "A category with this name exists in the project")
    audit.record(db, ctx, "category.create", "category", c.id, project_id=project.id, diff=audit.created({"name": name}))
    db.commit()
    return success_response({"category": _out(c)})


@router.patch("/projects/{project_id}/categories/{cid}")
def rename_category(project_id: str, cid: str, body: CatBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    c = _cat(db, project, cid)
    if c is None:
        return json_response(ResponseCode.NOT_FOUND, "Category not found")
    name = _name(body.name)
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, f"name is required (max {MAX_NAME})")
    old = c.name
    c.name, c.updated_at = name, _now()
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "A category with this name exists in the project")
    audit.record(db, ctx, "category.update", "category", c.id, project_id=project.id, diff={"name": [old, name]})
    db.commit()
    return success_response({"category": _out(c)})


@router.delete("/projects/{project_id}/categories/{cid}")
def delete_category(project_id: str, cid: str, network: str = Query(...), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    c = _cat(db, project, cid)
    if c is None:
        return json_response(ResponseCode.NOT_FOUND, "Category not found")
    moved = db.execute(select(func.count()).select_from(CatLink).where(CatLink.category_id == c.id)).scalar_one()
    db.execute(delete(CatLink).where(CatLink.category_id == c.id).execution_options(synchronize_session=False))
    audit.record(db, ctx, "category.delete", "category", c.id, project_id=project.id,
                 diff=audit.removed({"name": c.name, "channels_uncategorized": moved}))
    db.delete(c)
    db.commit()
    return success_response({"deleted": cid, "channels_uncategorized": moved})


@router.put("/projects/{project_id}/categories/order")
def order_categories(project_id: str, body: OrderBody, db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    cats = {c.id: c for c in db.execute(select(Cat).where(Cat.project_id == project.id)).scalars()}
    sent = [e.id for e in body.categories]
    if sorted(sent) != sorted(cats):
        return json_response(ResponseCode.BAD_REQUEST, "Send every category of the project exactly once")
    linked = set(_project_channel_ids(db, project)) - _thread_ids(db, _project_channel_ids(db, project))
    seen = set()
    for e in body.categories:
        for ch in e.channels:
            if ch not in linked or ch in seen:
                return json_response(ResponseCode.BAD_REQUEST, "channels: project channels (not threads), each once")
            seen.add(ch)
    if body.uncategorized is not None:
        loose = [ch for ch in body.uncategorized]
        if len(set(loose)) != len(loose) or any(ch not in linked or ch in seen for ch in loose):
            return json_response(ResponseCode.BAD_REQUEST, "uncategorized: project channels not in a category (not threads), each once")
        project.uncategorized_order = loose
    before = {c.id: c.position for c in cats.values()}
    db.execute(delete(CatLink).where(CatLink.project_id == project.id).execution_options(synchronize_session=False))
    for pos, e in enumerate(body.categories, start=1):
        cats[e.id].position = pos
        for cpos, ch in enumerate(e.channels, start=1):
            db.add(CatLink(project_id=project.id, channel_id=ch, category_id=e.id, position=cpos))
    audit.record(db, ctx, "category.order", "project", project.id, project_id=project.id,
                 diff={"categories": [before, {c: cats[c].position for c in cats}],
                       "uncategorized": [None, len(linked - seen)]})
    db.commit()
    return sidebar_payload(db, ctx, project, x_workspace_token, authorization)


@router.post("/projects/{project_id}/channels/new")
def create_channel(project_id: str, body: NewChannelBody, db: Session = Depends(get_db),
                   x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """A new channel inside the project (the new UI's ＋チャンネル): made the way #全体 and #通知 are made
    (public, the creator as member, linked in the same transaction), optionally placed in a category."""
    import uuid as _uuid
    from app.models import ChannelHumanMember, ChannelMember
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    title = _name(body.title)
    if not title:
        return json_response(ResponseCode.BAD_REQUEST, f"title is required (max {MAX_NAME})")
    cat = _cat(db, project, body.category_id) if body.category_id else None
    if body.category_id and cat is None:
        return json_response(ResponseCode.NOT_FOUND, "Category not found in this project")
    ch = Channel(workspace_id=project.workspace_id, name=f"channel-{_uuid.uuid4().hex[:8]}", title=title,
                 title_manually_set=True, created_by=ctx.viewer.label, status="active", is_channel=True,
                 visibility="public", response_mode="proactive")
    db.add(ch)
    db.flush()
    if ctx.viewer.email:
        db.add(ChannelHumanMember(channel_id=ch.id, user_email=ctx.viewer.email))
    elif ctx.viewer.is_agent and ctx.viewer.agent_name:
        db.add(ChannelMember(channel_id=ch.id, agent_name=ctx.viewer.agent_name))
    db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
    db.flush()                       # the category link refers to the project-channel link
    if cat is not None:
        place(db, project, ch.id, cat)
    audit.record(db, ctx, "channel.link", "channel", ch.id, project_id=project.id,
                 diff=audit.created({"channel": ch.name, "title": title, "created": True, "category": cat.name if cat else None}))
    db.commit()
    return success_response({"channel": {"id": ch.id, "name": ch.name, "title": title, "category_id": cat.id if cat else None}})


@router.put("/projects/{project_id}/channels/{channel_id}/category")
def move_channel(project_id: str, channel_id: str, body: MoveBody, db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id, edit=True)
    if err:
        return err
    if channel_id not in _project_channel_ids(db, project) or _thread_ids(db, [channel_id]):
        return json_response(ResponseCode.BAD_REQUEST, "Not a channel of this project (threads have no category)")
    target = None
    if body.category_id:
        target = _cat(db, project, body.category_id)
        if target is None:
            return json_response(ResponseCode.BAD_REQUEST, "category_id must be a category of this project")
    old = db.execute(select(CatLink.category_id).where(CatLink.project_id == project.id,
                                                      CatLink.channel_id == channel_id)).scalar_one_or_none()
    place(db, project, channel_id, target)
    audit.record(db, ctx, "category.move", "channel", channel_id, project_id=project.id,
                 diff={"category_id": [old, target.id if target else None]})
    db.commit()
    return success_response({"channel_id": channel_id, "category_id": target.id if target else None})


# ---------------------------------------------------------------------------
# Sidebar (the second column, one call)
# ---------------------------------------------------------------------------

def _hidden(db, ctx, token, authorization) -> set:
    from app.services.access_model import hidden_channel_names, resolve_principal
    return hidden_channel_names(db, ctx.wid, resolve_principal(db, ctx.workspace, token, authorization))


def sidebar_payload(db, ctx, project: Project, token, authorization):
    from app.oadev.stall import is_stalled
    hidden = _hidden(db, ctx, token, authorization)
    ids = _project_channel_ids(db, project)
    threads = _thread_ids(db, ids)
    chans = {c.id: c for c in db.execute(select(Channel).where(Channel.id.in_(ids), Channel.status != "deleted")).scalars()
             if c.name not in hidden and c.id not in threads} if ids else {}
    tlinks = db.execute(select(OadevThreadLink, Channel).join(Channel, Channel.id == OadevThreadLink.channel_id)
                        .where(OadevThreadLink.parent_channel_id.in_(list(chans)), Channel.status == "active")).all() \
        if chans else []
    by_parent = {}
    for lk, th in tlinks:
        if th.name not in hidden:
            th._oadev_root = lk.root_event_id   # U15-3: the post it was made from
            by_parent.setdefault(lk.parent_channel_id, []).append(th)

    # N3 (N-a): the 作業連絡 channel sits in its own folded "仕組み" group, not among the channels people talk in
    work_id = getattr(project, "work_channel_id", None)

    def ch_out(c: Channel) -> dict:
        ths = sorted(by_parent.get(c.id, []), key=lambda t: -(t.last_event_at or 0))[:20]
        return {"id": c.id, "name": c.name, "title": c.title, "status": c.status,
                "brief": c.id == project.brief_channel_id, "notify": c.id == project.notify_channel_id,
                "work": c.id == work_id, "last_event_at": c.last_event_at,
                "threads": [{"id": t.id, "name": t.name, "title": t.title, "last_event_at": t.last_event_at,
                             "root_event_id": getattr(t, "_oadev_root", None)} for t in ths]}

    # U18: the brief and notification channels, for the fixed section on top (additive: they stay listed below too)
    pinned = [chans[cid] for cid in (project.brief_channel_id, project.notify_channel_id) if cid and cid in chans]
    links = db.execute(select(CatLink).where(CatLink.project_id == project.id)).scalars().all()
    placed = {lk.channel_id for lk in links}
    cats = []
    for c in db.execute(select(Cat).where(Cat.project_id == project.id).order_by(Cat.position, Cat.name)).scalars():
        mine = sorted([lk for lk in links if lk.category_id == c.id], key=lambda lk: lk.position)
        cats.append({**_out(c), "channels": [ch_out(chans[lk.channel_id]) for lk in mine if lk.channel_id in chans]})
    # U16 (k018): the stored order first; channels it does not know yet (new ones) follow in the automatic order
    stored = {cid: i for i, cid in enumerate(getattr(project, "uncategorized_order", None) or [])}
    loose = sorted([ch for cid, ch in chans.items() if cid not in placed and cid != work_id],
                   key=lambda ch: (ch.id not in stored, stored.get(ch.id, 0),
                                   ch.id != project.brief_channel_id, ch.id != project.notify_channel_id, (ch.title or ch.name)))
    now = datetime.now(timezone.utc)
    open_tasks = db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id,
                                                      ProjectTask.status.in_(OPEN))).scalars().all()
    fixed = {
        "tasks": {"open": len(open_tasks), "stalled": sum(1 for t in open_tasks if t.member_id and is_stalled(t, now))},
        "docs": db.execute(select(func.count(Doc.id)).where(Doc.project_id == project.id, Doc.status == "active")).scalar_one(),
        "members": db.execute(select(func.count(ProjectMember.id)).where(ProjectMember.project_id == project.id)).scalar_one(),
    }
    return success_response({"project": {"id": project.id, "name": project.name, "status": project.status,
                                         "icon": getattr(project, "icon", None) or None, "label": getattr(project, "label", None) or None,
                                         "brief_channel_id": project.brief_channel_id,
                                         "notify_channel_id": project.notify_channel_id, "work_channel_id": work_id},
                             "fixed": fixed, "pinned": [ch_out(c) for c in pinned],
                             "system": [ch_out(chans[work_id])] if work_id and work_id in chans else [],
                             "categories": cats, "uncategorized": [ch_out(c) for c in loose]})


@router.get("/projects/{project_id}/sidebar")
def sidebar(project_id: str, network: str = Query(...), db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    return sidebar_payload(db, ctx, project, x_workspace_token, authorization)


@router.get("/oadev/channel-index")
def channel_index(network: str = Query(...), db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Every project's channel names in one call, a fixed number of queries (speed-up, Kie 2026-11-30).

    For screens that only need "which project does this channel belong to, and what is it called": the Ctrl+K
    palette and the 「その他」 column. They used to read every project's sidebar, one request per project (about
    600 on the acceptance stack), which queued the palette's own search behind them. Visibility is the sidebar's:
    deleted channels and channels hidden from this viewer are left out; thread channels are listed under their parent."""
    from app.oadev.projects_router import _load_view
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    hidden = _hidden(db, ctx, x_workspace_token, authorization)
    projects = db.execute(select(Project).where(Project.workspace_id == ctx.workspace.id)
                          .order_by(Project.created_at)).scalars().all()
    ids = [p.id for p in projects]
    rows = db.execute(select(ProjectChannel.project_id, Channel).join(Channel, Channel.id == ProjectChannel.channel_id)
                      .where(ProjectChannel.project_id.in_(ids), Channel.status != "deleted")).all() if ids else []
    cids = [c.id for _, c in rows]
    threads = _thread_ids(db, cids)
    by_parent: dict = {}
    if cids:
        for lk, th in db.execute(select(OadevThreadLink, Channel).join(Channel, Channel.id == OadevThreadLink.channel_id)
                                 .where(OadevThreadLink.parent_channel_id.in_(cids), Channel.status == "active")).all():
            if th.name not in hidden:
                by_parent.setdefault(lk.parent_channel_id, []).append(th)
    by_project: dict = {}
    for pid, c in rows:
        if c.name in hidden or c.id in threads:
            continue
        ths = sorted(by_parent.get(c.id, []), key=lambda t: -(t.last_event_at or 0))[:20]
        by_project.setdefault(pid, []).append({
            "id": c.id, "name": c.name, "title": c.title, "status": c.status, "last_event_at": c.last_event_at,
            "threads": [{"id": t.id, "name": t.name, "title": t.title, "last_event_at": t.last_event_at} for t in ths]})
    return success_response({"projects": [
        {"id": p.id, "name": p.name, "status": p.status, "channels": by_project.get(p.id, [])} for p in projects]})
