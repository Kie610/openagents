"""A channel's pinned posts (OAdev fork, U21; Kie 2026-11-29, k019).

    GET    /v1/oadev/channels/{name}/pins?network=                the pins, newest first, each with its post
    POST   /v1/oadev/channels/{name}/pins {network, event_id}     pin a post of this channel
    DELETE /v1/oadev/channels/{name}/pins/{event_id}?network=     unpin it

Settled with bit (the recommended form): a channel's pins are shared; whoever may post in the channel pins and
unpins (a signed-in workspace member, or an agent); at most PIN_LIMIT per channel; pinning posts no notice — the
list shows who pinned it and when. Reading needs only that the caller sees the channel. A closed channel
(archived, e.g. a closed project's) keeps its pins but takes no changes. Every change is audited.
"""

from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import EventRecord
from app.oadev import audit
from app.oadev.models import OadevMessagePin as Pin
from app.oadev.projects_router import _channel_by_name, _load_view, _visible_channel, router
from app.response import ResponseCode, json_response, success_response

PIN_LIMIT = 50


class PinBody(BaseModel):
    network: str
    event_id: str


def _may_pin(ctx) -> bool:
    v = ctx.viewer
    if v.is_agent:
        return True
    return v.is_human and bool(v.email) and ctx.role in ("member", "admin", "owner")


def _who(ctx) -> str:
    v = ctx.viewer
    return v.agent_name if v.is_agent and v.agent_name else (v.email or "")


def _event_out(e: Optional[EventRecord]) -> Optional[dict]:
    if e is None:
        return None
    return {"id": e.id, "type": e.type, "source": e.source, "target": e.target,
            "payload": e.payload or {}, "metadata": e.metadata_ or {}, "timestamp": e.timestamp}


def _listing(db: Session, ch) -> dict:
    rows = db.execute(select(Pin).where(Pin.channel_id == ch.id).order_by(Pin.pinned_at.desc())).scalars().all()
    events = {e.id: e for e in db.execute(select(EventRecord).where(EventRecord.id.in_([r.event_id for r in rows])))
              .scalars().all()} if rows else {}
    pins = [{"event_id": r.event_id, "pinned_by": r.pinned_by,
             "pinned_at": r.pinned_at.isoformat() if r.pinned_at else None,
             "event": _event_out(events.get(r.event_id))} for r in rows]
    return {"pins": pins, "limit": PIN_LIMIT}


def _channel(db, ctx, name):
    ch = _channel_by_name(db, ctx, name)
    if not _visible_channel(db, ctx, ch):
        return None, json_response(ResponseCode.NOT_FOUND, "Channel not found")
    return ch, None


@router.get("/oadev/channels/{name}/pins")
def list_pins(name: str, network: str = Query(...), db: Session = Depends(get_db),
              x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    ch, err = _channel(db, ctx, name)
    if err:
        return err
    return success_response(_listing(db, ch))


@router.post("/oadev/channels/{name}/pins")
def add_pin(name: str, body: PinBody, db: Session = Depends(get_db),
            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    ch, err = _channel(db, ctx, name)
    if err:
        return err
    if not _may_pin(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only those who may post in the channel can pin")
    if ch.status != "active":
        return json_response(ResponseCode.CONFLICT, "This channel is closed")
    ev = db.get(EventRecord, body.event_id)
    if ev is None or ev.target != f"channel/{ch.name}" or not (ev.type or "").startswith("workspace.message") \
            or ev.type == "workspace.message.recalled":
        return json_response(ResponseCode.NOT_FOUND, "Post not found in this channel")
    existing = db.execute(select(Pin).where(Pin.channel_id == ch.id, Pin.event_id == ev.id)).scalar_one_or_none()
    if existing is None:
        count = len(db.execute(select(Pin.id).where(Pin.channel_id == ch.id)).all())
        if count >= PIN_LIMIT:
            return json_response(ResponseCode.CONFLICT, f"A channel holds at most {PIN_LIMIT} pins; unpin one first")
        db.add(Pin(workspace_id=ctx.wid, channel_id=ch.id, event_id=ev.id, pinned_by=_who(ctx)))
        audit.record(db, ctx, "message.pin", "channel", ch.id, diff={"event_id": [None, ev.id]})
        try:
            db.commit()
        except IntegrityError:   # pinned at the same moment by someone else: the pin is there either way
            db.rollback()
    return success_response(_listing(db, ch))


@router.delete("/oadev/channels/{name}/pins/{event_id}")
def remove_pin(name: str, event_id: str, network: str = Query(...), db: Session = Depends(get_db),
               x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    ch, err = _channel(db, ctx, name)
    if err:
        return err
    if not _may_pin(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only those who may post in the channel can unpin")
    if ch.status != "active":
        return json_response(ResponseCode.CONFLICT, "This channel is closed")
    row = db.execute(select(Pin).where(Pin.channel_id == ch.id, Pin.event_id == event_id)).scalar_one_or_none()
    if row is not None:
        db.delete(row)
        audit.record(db, ctx, "message.unpin", "channel", ch.id, diff={"event_id": [event_id, None]})
        db.commit()
    return success_response(_listing(db, ch))
