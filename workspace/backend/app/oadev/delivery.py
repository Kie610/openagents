"""Delivery of assignment messages (OAdev fork, prototypes 2-3).

One path for every assignment message: the request notice (create /
re-request / reassign), stall reminders and owner escalations.

- Agents: a chat message in the item's channel (a task's channel_id) or else
  the project's 作業連絡 channel (N3, N-a; made when first needed), sent as
  ``system:projects`` with ``metadata.target_agents`` set explicitly. System
  senders skip workspace_mod's routing (no passive-mode / leading-mention
  rules), so the target list is exactly what we set — the same way upstream
  timers wake their agent. The agent is made a ChannelMember of that channel
  first, because agents only receive events of channels they belong to
  (GET /v1/events?member=...). Agents never go to #通知.
- People: an inbox notification (+ push) through services.notify, and a
  record post that mentions nobody and wakes nobody: in the item's own
  channel when it has one, and on #通知 when the project's notify_settings
  carry needs-action (N-b default: on).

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


# N3 (N-b, Kie 2026-11-30): what #通知 carries; a project's notify_settings overrides these
NOTIFY_DEFAULTS = {"action": True, "closing": True, "done": False, "approval_result": False}


def notify_settings(project: Project) -> dict:
    got = project.notify_settings if isinstance(getattr(project, "notify_settings", None), dict) else {}
    return {k: bool(got.get(k, v)) for k, v in NOTIFY_DEFAULTS.items()}


def _live(db: Session, project: Project, channel_id: Optional[str]) -> Optional[Channel]:
    if not channel_id:
        return None
    ch = db.get(Channel, channel_id)
    if ch is None or ch.status == "deleted" or str(ch.workspace_id) != str(project.workspace_id):
        return None
    return ch


def notify_channel(db: Session, project: Project) -> Optional[Channel]:
    """#通知 (prototype 13 §11), else the brief channel (projects made before #通知 existed)."""
    return _live(db, project, getattr(project, "notify_channel_id", None)) or _brief_channel(db, project)


def work_channel(db: Session, project: Project) -> Optional[Channel]:
    """N3 (N-a case a): the project's 作業連絡 channel — agents' work instructions that have no task channel.
    Made the first time it is needed (a project from before N3 has none). People can open it; nobody is notified."""
    ch = _live(db, project, getattr(project, "work_channel_id", None))
    if ch is not None:
        return ch
    if not hasattr(project, "work_channel_id"):
        return notify_channel(db, project)
    from app.oadev.taskchannels import create_work_channel
    ch = create_work_channel(db, project)
    db.flush()
    return ch


def resolve_channel(db: Session, project: Project, channel_id: Optional[str] = None) -> Optional[Channel]:
    """Where a person's record post goes: the item's own channel, else #通知, else the brief channel."""
    return _live(db, project, channel_id) or notify_channel(db, project)


def post_notice(db: Session, workspace: Workspace, project: Project, setting: str, content: str, meta: dict) -> bool:
    """N3: a record post on #通知 (written by the system, wakes nobody, mentions nobody) when the project's
    notify_settings carry `setting`. Best effort."""
    try:
        if not notify_settings(project).get(setting):
            return False
        ch = notify_channel(db, project)
        if ch is None:
            return False
        _post(db, workspace, ch, content, [NO_AGENT], {**meta, "notice": setting})
        return True
    except Exception:  # noqa: BLE001
        logger.warning("oadev: #通知 post failed (%s)", setting, exc_info=True)
        db.rollback()
        return False


def _label(db: Session, emails: list) -> str:
    names = dict(db.execute(select(User.email, User.display_name).where(User.email.in_(emails))).all()) if emails else {}
    return "、".join(names.get(e) or e for e in emails)


def deliver(db: Session, workspace: Workspace, project: Project, recipients: Iterable[ProjectMember],
            content: str, *, title: str, meta: dict, channel_id: Optional[str] = None,
            person_text: Optional[str] = None) -> dict:
    """Send `content` to the given project members. Returns what was done (for tests / the run report).

    N3 (Kie 2026-11-30, N-a / N-b): one place decides where each part goes.
    - Agents: the item's own channel when it has one, else the project's 作業連絡 channel, addressed to them
      (they are woken). Never #通知, and agents are no longer made members of #通知.
    - People: an inbox row (the notification), and a record post that mentions nobody and wakes nobody — in the
      item's own channel when it has one, and on #通知 when the project carries needs-action there (the default).
      `person_text` is the people's wording (no agent steps); `content` when unset."""
    done = {"agents": [], "people": [], "posted": False, "notice": False}
    try:
        recipients = list(recipients)
        agents = [m.agent_name for m in recipients if m.member_kind == "agent" and m.agent_name]
        people_ids = [m.user_id for m in recipients if m.member_kind == "human" and m.user_id]
        emails = db.execute(select(User.email).where(User.id.in_(people_ids))).scalars().all() if people_ids else []

        if agents:
            channel = _live(db, project, channel_id) or work_channel(db, project)
            if channel is not None:
                for name in agents:
                    _ensure_channel_member(db, channel, name)
                db.commit()
                mentions = " ".join(f"@{a}" for a in agents)
                _post(db, workspace, channel, f"{mentions} {content}".strip(), agents, meta)
                done["agents"] = agents
                done["posted"] = True

        if emails:
            text = person_text or content
            own = _live(db, project, channel_id)
            note = f"{text}\n（{_label(db, emails)} の番。受信箱から操作できます）"
            if own is not None:
                _post(db, workspace, own, note, [NO_AGENT], meta)
                done["posted"] = True
            if post_notice(db, workspace, project, "action", note, meta):
                done["notice"] = True
            target = own or notify_channel(db, project)
            from app.services.notify import notify
            for email in emails:
                notify(db, str(workspace.id), source=SOURCE, title=title, message=text,
                       channel_name=target.name if target is not None else None,
                       recipient_email=email, kind="oadev_assignment",
                       action_ref=meta.get("assignment_id"))
            db.commit()
            done["people"] = list(emails)
    except Exception:  # noqa: BLE001 — the state change that triggered this is already committed
        logger.warning("oadev: assignment delivery failed (%s)", meta.get("kind"), exc_info=True)
        db.rollback()
    return done
