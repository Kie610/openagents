"""Delivery of assignment messages (OAdev fork, prototypes 2-3).

One path for every assignment message: the request notice (create /
re-request / reassign), stall reminders and owner escalations.

- Agents: a chat message in the item's channel (a task's channel_id) or else
  the project's brief channel, sent as
  ``system:projects`` with ``metadata.target_agents`` set explicitly. System
  senders skip workspace_mod's routing (no passive-mode / leading-mention
  rules), so the target list is exactly what we set — the same way upstream
  timers wake their agent. The agent is made a ChannelMember of the brief
  channel first, because agents only receive events of channels they belong
  to (GET /v1/events?member=...). No brief channel → no chat delivery.
- People: an inbox notification (+ push) through services.notify, whether or
  not a brief channel is set; when there is one the message is also posted
  there for the record, targeted at no agent.

Best effort: a failed delivery is logged and never fails the caller.
"""

import logging
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Channel, ChannelMember, User, Workspace
from app.oadev.models import Project, ProjectMember

logger = logging.getLogger(__name__)

SOURCE = "system:projects"
NO_AGENT = "__no_response__"  # upstream sentinel: wake nobody


def _brief_channel(db: Session, project: Project) -> Optional[Channel]:
    if not project.brief_channel_id:
        return None
    ch = db.get(Channel, project.brief_channel_id)
    return ch if ch is not None and ch.status != "deleted" else None


def _ensure_channel_member(db: Session, channel: Channel, agent_name: str) -> None:
    exists = db.execute(
        select(ChannelMember).where(ChannelMember.channel_id == channel.id, ChannelMember.agent_name == agent_name)
    ).scalar_one_or_none()
    if exists is None:
        db.add(ChannelMember(channel_id=channel.id, agent_name=agent_name))
        db.flush()


def _post(db: Session, workspace: Workspace, channel: Channel, content: str, targets: list, meta: dict) -> None:
    from app.routers.network import _emit_event_blocking
    from openagents.core.onm_events import Event
    event = Event(
        type="workspace.message.posted",
        source=SOURCE,
        target=f"channel/{channel.name}",
        payload={"content": content, "message_type": "chat"},
        metadata={"target_agents": targets, "oadev": meta},
    )
    _emit_event_blocking(event, workspace, db, token=workspace.password_hash)


def resolve_channel(db: Session, project: Project, channel_id: Optional[str] = None) -> Optional[Channel]:
    """Where a message goes: the item's own channel (tasks, prototype 4), else the project's notification
    channel (prototype 13 §11), else the brief channel (projects without one, as before)."""
    if channel_id:
        ch = db.get(Channel, channel_id)
        if ch is not None and ch.status != "deleted" and str(ch.workspace_id) == str(project.workspace_id):
            return ch
    if getattr(project, "notify_channel_id", None):
        ch = db.get(Channel, project.notify_channel_id)
        if ch is not None and ch.status != "deleted":
            return ch
    return _brief_channel(db, project)


def deliver(db: Session, workspace: Workspace, project: Project, recipients: Iterable[ProjectMember],
            content: str, *, title: str, meta: dict, channel_id: Optional[str] = None) -> dict:
    """Send `content` to the given project members. Returns what was done (for tests / the run report).
    `channel_id` (a task's own channel) wins over the brief channel when set."""
    done = {"agents": [], "people": [], "posted": False}
    try:
        recipients = list(recipients)
        agents = [m.agent_name for m in recipients if m.member_kind == "agent" and m.agent_name]
        people_ids = [m.user_id for m in recipients if m.member_kind == "human" and m.user_id]
        emails = db.execute(select(User.email).where(User.id.in_(people_ids))).scalars().all() if people_ids else []

        channel = resolve_channel(db, project, channel_id)
        if channel is not None and (agents or emails):
            for name in agents:
                _ensure_channel_member(db, channel, name)
            db.commit()
            mentions = " ".join([f"@{a}" for a in agents] + [f"@{e}" for e in emails])
            _post(db, workspace, channel, f"{mentions} {content}".strip(), agents or [NO_AGENT], meta)
            done["agents"] = agents
            done["posted"] = True

        if emails:
            from app.services.notify import notify
            for email in emails:
                notify(db, str(workspace.id), source=SOURCE, title=title, message=content,
                       channel_name=channel.name if channel is not None else None,
                       recipient_email=email, kind="oadev_assignment",
                       action_ref=meta.get("assignment_id"))
            db.commit()
            done["people"] = list(emails)
    except Exception:  # noqa: BLE001 — the state change that triggered this is already committed
        logger.warning("oadev: assignment delivery failed (%s)", meta.get("kind"), exc_info=True)
        db.rollback()
    return done
