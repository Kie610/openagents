"""Discord-style threads (OAdev fork, prototype 13 §1).

    POST /v1/oadev/channels/{channel_id}/threads {network, root_event_id, title?}
    GET  /v1/oadev/channels/{channel_id}/threads?network=&active=true

A thread is a channel row plus a link (oadev_thread_links: parent, root post).
Unlike the upstream fork (a private copy of the history), a thread starts
empty, quotes its root post, and is visible to exactly those who can see the
parent: access_model asks resolve_hidden() / parent_of() here, so a change to
the parent's members applies to its threads at once. Agents of the parent are
copied in at creation (routing and mention candidates read ChannelMember);
more can be added later. No nesting; one thread per root post (a second
create returns the same thread).
"""

import uuid
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, ChannelHumanMember, ChannelMember, EventRecord
from app.oadev import audit
from app.oadev.models import OadevThreadLink as Link, ProjectChannel
from app.oadev.projects_router import _can_create, _is_uuid, _load_view, router
from app.response import ResponseCode, json_response, success_response

MAX_TITLE = 100


from app.oadev.threadlinks import is_thread, parent_of, resolve_hidden  # noqa: F401  (access_model uses these)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

class ThreadCreate(BaseModel):
    network: str
    root_event_id: str
    title: Optional[str] = None


def _visible_parent(db, ctx, channel_id, token, authorization):
    ch = db.get(Channel, channel_id) if _is_uuid(channel_id) else None
    if ch is None or str(ch.workspace_id) != ctx.wid or ch.status == "deleted":
        return None, json_response(ResponseCode.NOT_FOUND, "Channel not found")
    from app.services.access_model import hidden_channel_names, resolve_principal
    principal = resolve_principal(db, ctx.workspace, token, authorization)
    if ch.name in hidden_channel_names(db, ctx.wid, principal):
        return None, json_response(ResponseCode.NOT_FOUND, "Channel not found")
    return ch, None


def thread_out(db, link: Link, ch: Channel) -> dict:
    count = db.execute(select(func.count(EventRecord.id)).where(
        EventRecord.network_id == ch.workspace_id, EventRecord.target == f"channel/{ch.name}",
        EventRecord.type == "workspace.message.posted")).scalar_one()
    return {"id": ch.id, "name": ch.name, "title": ch.title, "parent_channel_id": link.parent_channel_id,
            "root_event_id": link.root_event_id, "status": ch.status, "archived": ch.status == "archived",
            "message_count": count, "last_event_at": ch.last_event_at,
            "created_by": link.created_by, "created_at": link.created_at.isoformat() if link.created_at else None}


def _root_text(ev: EventRecord) -> str:
    p = ev.payload if isinstance(ev.payload, dict) else {}
    text = " ".join(str(p.get("content") or p.get("text") or "").split())
    return text[:60] or "スレッド"


@router.post("/oadev/channels/{channel_id}/threads")
def create_thread(channel_id: str, body: ThreadCreate, db: Session = Depends(get_db),
                  x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _can_create(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only workspace members can start threads")
    parent, err = _visible_parent(db, ctx, channel_id, x_workspace_token, authorization)
    if err:
        return err
    if is_thread(db, parent.id):
        return json_response(ResponseCode.BAD_REQUEST, "A thread cannot have threads of its own")
    existing = db.execute(select(Link).where(Link.parent_channel_id == parent.id,
                                             Link.root_event_id == body.root_event_id)).scalar_one_or_none()
    if existing is not None:
        return success_response({"thread": thread_out(db, existing, db.get(Channel, existing.channel_id)), "created": False})
    root = db.get(EventRecord, body.root_event_id)
    if root is None or str(root.network_id) != ctx.wid or root.target != f"channel/{parent.name}" \
            or root.type != "workspace.message.posted":
        return json_response(ResponseCode.BAD_REQUEST, "root_event_id must be a message posted in this channel")
    title = (body.title or "").strip()[:MAX_TITLE] or _root_text(root)
    actor = ctx.viewer.label
    ch = Channel(workspace_id=parent.workspace_id, name=f"channel-{uuid.uuid4().hex[:8]}", title=title,
                 title_manually_set=bool(body.title), created_by=actor, master_agent=parent.master_agent,
                 response_mode=parent.response_mode or "proactive", status="active", is_channel=False,
                 visibility=parent.visibility, owner_email=parent.owner_email,
                 participants_can_invite=bool(parent.participants_can_invite),
                 members_can_add_agents=bool(parent.members_can_add_agents), director_email=parent.director_email)
    db.add(ch)
    db.flush()
    for m in db.execute(select(ChannelMember).where(ChannelMember.channel_id == parent.id)).scalars():
        db.add(ChannelMember(channel_id=ch.id, agent_name=m.agent_name))
    people = set(db.execute(select(ChannelHumanMember.user_email).where(
        ChannelHumanMember.channel_id == parent.id)).scalars())
    if ctx.viewer.email:
        people.add(ctx.viewer.email)
    for email in people:
        db.add(ChannelHumanMember(channel_id=ch.id, user_email=email))
    link = Link(channel_id=ch.id, workspace_id=parent.workspace_id, parent_channel_id=parent.id,
                root_event_id=root.id, created_by=actor)
    db.add(link)
    project_id = db.execute(select(ProjectChannel.project_id).where(
        ProjectChannel.channel_id == parent.id)).scalars().first()
    audit.record(db, ctx, "thread.create", "channel", ch.id, project_id=project_id,
                 diff=audit.created({"parent": parent.name, "root_event_id": root.id, "title": title}))
    try:
        db.commit()
    except IntegrityError:   # the same root, created meanwhile
        db.rollback()
        existing = db.execute(select(Link).where(Link.parent_channel_id == parent.id,
                                                 Link.root_event_id == body.root_event_id)).scalar_one()
        return success_response({"thread": thread_out(db, existing, db.get(Channel, existing.channel_id)), "created": False})
    return success_response({"thread": thread_out(db, link, ch), "created": True})


@router.get("/oadev/channels/{channel_id}/threads")
def list_threads(channel_id: str, network: str = Query(...), active: bool = Query(False), db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    parent, err = _visible_parent(db, ctx, channel_id, x_workspace_token, authorization)
    if err:
        return err
    rows = db.execute(select(Link, Channel).join(Channel, Channel.id == Link.channel_id)
                      .where(Link.parent_channel_id == parent.id, Channel.status != "deleted")).all()
    if active:
        rows = [(lk, ch) for lk, ch in rows if ch.status == "active"]
    rows.sort(key=lambda r: -(r[1].last_event_at or 0))
    return success_response({"threads": [thread_out(db, lk, ch) for lk, ch in rows]})
