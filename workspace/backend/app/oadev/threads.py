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

U15-3 (Kie 2026-11-29): a new thread is announced in the parent channel by a system notice (it wakes nobody),
carrying the thread's name and title so the screen can link to it; GET .../threads/{id}/root returns the post a
thread was made from, shown at the top of the thread.

    GET  /v1/oadev/threads/{thread_channel_id}/root?network=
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
NOTICE_SOURCE = "system:threads"
NO_AGENT = "__no_response__"   # upstream sentinel: wake nobody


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
    _announce(db, ctx, parent, ch, root)
    return success_response({"thread": thread_out(db, link, ch), "created": True})


def _display_name(db, ctx) -> str:
    if ctx.viewer.email:
        from app.models import User
        u = db.execute(select(User).where(User.email == ctx.viewer.email)).scalar_one_or_none()
        return (u.display_name if u and u.display_name else ctx.viewer.email)
    return ctx.viewer.agent_name or "OAdev"


def _announce(db, ctx, parent: Channel, ch: Channel, root: EventRecord) -> None:
    """U15-3: 「スレッドを作成した」 in the parent channel, for the record and as a way in. Best effort."""
    try:
        from app.routers.network import _emit_event_blocking
        from openagents.core.onm_events import Event
        who = _display_name(db, ctx)
        event = Event(
            type="workspace.message.posted", source=NOTICE_SOURCE, target=f"channel/{parent.name}",
            payload={"content": f"🧵 {who} がスレッド「{ch.title}」を作成しました", "message_type": "chat", "sender_name": "スレッド"},
            metadata={"target_agents": [NO_AGENT],
                      "oadev": {"kind": "thread.created", "thread": {"id": ch.id, "name": ch.name, "title": ch.title},
                                "root_event_id": root.id, "by": ctx.viewer.label}},
        )
        _emit_event_blocking(event, ctx.workspace, db, token=ctx.workspace.password_hash)
    except Exception:   # the thread exists either way
        import logging
        logging.getLogger(__name__).warning("thread notice failed", exc_info=True)


@router.get("/oadev/threads/{thread_id}/root")
def thread_root(thread_id: str, network: str = Query(...), db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """U15-3: the post a thread was made from (shown first in the thread). Visible to those who see the parent."""
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    link = db.execute(select(Link).where(Link.channel_id == thread_id)).scalar_one_or_none() if _is_uuid(thread_id) else None
    if link is None or str(link.workspace_id) != ctx.wid:
        return json_response(ResponseCode.NOT_FOUND, "Thread not found")
    parent, err = _visible_parent(db, ctx, link.parent_channel_id, x_workspace_token, authorization)
    if err:
        return err
    root = db.get(EventRecord, link.root_event_id)
    ch = db.get(Channel, link.channel_id)
    out = None
    if root is not None:
        out = {"id": root.id, "type": root.type, "source": root.source, "target": root.target,
               "payload": root.payload or {}, "metadata": root.metadata_ or {},
               "timestamp": root.timestamp}
    return success_response({"thread": thread_out(db, link, ch), "parent": {"id": parent.id, "name": parent.name, "title": parent.title},
                             "root": out})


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
