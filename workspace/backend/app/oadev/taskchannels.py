"""A task's own channel (OAdev fork, prototype 13 §3).

Created with the task (create_channel: true) in the same transaction — the row
is inserted directly, not through upstream's channel event, so a failure leaves
nothing behind. Name: upstream style "channel-xxxx"; title: the task title (kept
in step). Placed in the category the caller chose, else the project's "タスク"
category. Members: the assignee (an agent joins as ChannelMember), the requester
and the project's human owners. Archived when the task is done / declined,
restored when it is reopened or re-requested.
"""

import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Channel, ChannelHumanMember, ChannelMember, User
from app.oadev import audit
from app.oadev.models import OadevTaskChannel, Project, ProjectChannel, ProjectMember, ProjectTask


def create_for(db: Session, ctx, project: Project, t: ProjectTask, member: ProjectMember, category=None) -> Channel:
    from app.oadev.categories import ensure_category, place
    ch = Channel(workspace_id=project.workspace_id, name=f"channel-{uuid.uuid4().hex[:8]}", title=t.title,
                 title_manually_set=True, created_by=ctx.viewer.label, status="active", is_channel=True,
                 visibility="public", response_mode="proactive")
    db.add(ch)
    db.flush()
    if member.member_kind == "agent" and member.agent_name:
        db.add(ChannelMember(channel_id=ch.id, agent_name=member.agent_name))
    people = set(db.execute(select(User.email).join(ProjectMember, ProjectMember.user_id == User.id).where(
        ProjectMember.project_id == project.id, ProjectMember.role == "owner")).scalars())
    if ctx.viewer.email:
        people.add(ctx.viewer.email)
    if member.member_kind == "human" and member.user_id:
        email = db.execute(select(User.email).where(User.id == member.user_id)).scalar_one_or_none()
        if email:
            people.add(email)
    for email in people:
        db.add(ChannelHumanMember(channel_id=ch.id, user_email=email))
    db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
    db.flush()
    place(db, project, ch.id, category or ensure_category(db, ctx, project))
    db.add(OadevTaskChannel(task_id=t.id, channel_id=ch.id))
    t.channel_id = ch.id
    audit.record(db, ctx, "channel.link", "channel", ch.id, project_id=project.id,
                 diff=audit.created({"channel": ch.name, "created": True, "task_id": t.id}))
    return ch


def create_project_channels(db: Session, ctx, project: Project) -> tuple:
    """Prototype 13 §11: #全体 (the brief, the project's entrance) and #通知 (where notifications go).
    Both public, uncategorized, the creator as member; same transaction as the project."""
    made = []
    for title in ("全体", "通知"):
        ch = Channel(workspace_id=project.workspace_id, name=f"channel-{uuid.uuid4().hex[:8]}", title=title,
                     title_manually_set=True, created_by=ctx.viewer.label, status="active", is_channel=True,
                     visibility="public", response_mode="proactive")
        db.add(ch)
        db.flush()
        if ctx.viewer.email:
            db.add(ChannelHumanMember(channel_id=ch.id, user_email=ctx.viewer.email))
        elif ctx.viewer.is_agent and ctx.viewer.agent_name:
            db.add(ChannelMember(channel_id=ch.id, agent_name=ctx.viewer.agent_name))
        db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
        audit.record(db, ctx, "channel.link", "channel", ch.id, project_id=project.id,
                     diff=audit.created({"channel": ch.name, "created": True, "role": "brief" if title == "全体" else "notify"}))
        made.append(ch)
    db.flush()
    project.brief_channel_id, project.notify_channel_id = made[0].id, made[1].id
    return tuple(made)


WORK_TITLE = "作業連絡"


def create_work_channel(db: Session, project: Project) -> Channel:
    """N3 (N-a case a): the project's 作業連絡 channel, where work instructions to agents go when the item has no
    channel of its own. Public, uncategorized; the project's human owners are members so they can read it (the
    system posts there; nobody is notified). The caller commits."""
    ch = Channel(workspace_id=project.workspace_id, name=f"channel-{uuid.uuid4().hex[:8]}", title=WORK_TITLE,
                 title_manually_set=True, created_by="system:projects", status="active", is_channel=True,
                 visibility="public", response_mode="proactive")
    db.add(ch)
    db.flush()
    for email in set(db.execute(select(User.email).join(ProjectMember, ProjectMember.user_id == User.id).where(
            ProjectMember.project_id == project.id, ProjectMember.role == "owner")).scalars()):
        db.add(ChannelHumanMember(channel_id=ch.id, user_email=email))
    db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
    project.work_channel_id = ch.id
    db.flush()
    return ch


def own_channel(db: Session, task_id: str) -> Optional[Channel]:
    cid = db.execute(select(OadevTaskChannel.channel_id).where(OadevTaskChannel.task_id == task_id)).scalar_one_or_none()
    return db.get(Channel, cid) if cid else None


def set_archived(db: Session, task_id: str, archived: bool) -> None:
    ch = own_channel(db, task_id)
    if ch is None or ch.status == "deleted":
        return
    want = "archived" if archived else "active"
    if ch.status != want:
        ch.status = want


def follow_title(db: Session, task_id: str, title: str) -> None:
    ch = own_channel(db, task_id)
    if ch is not None:   # created with title_manually_set so upstream auto-titling leaves it alone
        ch.title = title
