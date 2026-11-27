"""Thread ↔ parent lookups used by app/services/access_model.py (OAdev fork, prototype 13 §1).
No router imports here, so the upstream access check can call it from anywhere."""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Channel
from app.oadev.models import OadevThreadLink as Link


def resolve_hidden(db: Session, workspace_id: str, hidden: set) -> set:
    """A thread is hidden exactly when its parent is."""
    rows = db.execute(
        select(Channel.name, Link.parent_channel_id).join(Link, Link.channel_id == Channel.id)
        .where(Link.workspace_id == str(workspace_id))
    ).all()
    if not rows:
        return hidden
    parent_names = dict(db.execute(select(Channel.id, Channel.name).where(
        Channel.id.in_({p for _, p in rows}))).all())
    out = set(hidden)
    for name, parent_id in rows:
        if parent_names.get(parent_id) in hidden:
            out.add(name)
        else:
            out.discard(name)
    return out


def parent_of(db: Session, channel: Channel) -> Optional[Channel]:
    if channel is None or getattr(channel, "id", None) is None:
        return None
    pid = db.execute(select(Link.parent_channel_id).where(Link.channel_id == channel.id)).scalar_one_or_none()
    return db.get(Channel, pid) if pid else None


def is_thread(db: Session, channel_id: str) -> bool:
    return db.execute(select(Link.channel_id).where(Link.channel_id == channel_id)).first() is not None
