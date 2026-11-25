"""Project prototype 1 tables (fork-only).

A project is a shared group of channels and members inside one workspace.
Channel rows are referenced by ``channels.id`` (UUID FK), matching every
other channel child table; the API speaks channel *names* and resolves them.
The project's status note is the brief of ``brief_channel_id`` (ChannelBrief
stays the source of truth — no copy is kept here).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


PROJECT_STATUSES = ("active", "archived")
MEMBER_ROLES = ("owner", "member")


class Project(Base):
    __tablename__ = "projects"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    code_location = Column(Text, nullable=True)
    brief_channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True)
    status = Column(Text, nullable=False, default="active", server_default="active")
    created_by = Column(Text, nullable=True)  # "human:<email>" | "openagents:<agent>" | "machine"
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_projects_workspace_name"),
        Index("idx_projects_workspace", "workspace_id"),
    )


class ProjectMember(Base):
    """A human (users.id) or an agent (agent_name) in a project — exactly one."""
    __tablename__ = "project_members"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    member_kind = Column(Text, nullable=False)  # human | agent
    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    # No FK: WorkspaceMember's key is (workspace_id, agent_name); the router
    # validates the agent exists in the project's workspace.
    agent_name = Column(Text, nullable=True)
    role = Column(Text, nullable=False, default="member", server_default="member")
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint(
            "(member_kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL)"
            " OR (member_kind = 'agent' AND agent_name IS NOT NULL AND user_id IS NULL)",
            name="ck_project_members_one_ref",
        ),
        Index("uq_project_members_user", "project_id", "user_id", unique=True,
              postgresql_where=text("user_id IS NOT NULL"), sqlite_where=text("user_id IS NOT NULL")),
        Index("uq_project_members_agent", "project_id", "agent_name", unique=True,
              postgresql_where=text("agent_name IS NOT NULL"), sqlite_where=text("agent_name IS NOT NULL")),
    )


class ProjectChannel(Base):
    __tablename__ = "project_channels"

    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        PrimaryKeyConstraint("project_id", "channel_id"),
        Index("idx_project_channels_channel", "channel_id"),
    )


# Prototype 2: one assignee per (project, phase), with an acceptance state.
PHASES = ("research", "hearing", "design", "implementation", "test")  # validated in the app, not the DB
ASSIGNMENT_STATUSES = ("requested", "accepted", "declined", "in_progress", "done")
STATUS_CHECK = "status IN ('requested', 'accepted', 'declined', 'in_progress', 'done')"


class WorkItemStateMixin:
    """State, transition record and reminder state shared by assignments
    (prototypes 2-3) and tasks (prototype 4). The state machine that drives
    these columns lives in app.oadev.workitems."""

    status = Column(Text, nullable=False, default="requested", server_default="requested")
    note = Column(Text, nullable=True)
    decline_reason = Column(Text, nullable=True)
    requested_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    requested_by = Column(Text, nullable=True)
    responded_at = Column(DateTime(timezone=True), nullable=True)
    responded_by = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    # When the status last moved; note edits do not touch it (stall view, prototype 3).
    last_transition_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=text("NOW()"))
    # Prototype 3: reminder state, reset on every transition.
    last_reminded_at = Column(DateTime(timezone=True), nullable=True)
    remind_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    escalated_at = Column(DateTime(timezone=True), nullable=True)


class ProjectAssignment(WorkItemStateMixin, Base):
    __tablename__ = "project_assignments"
    KIND = "assignment"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    phase = Column(Text, nullable=False)
    # RESTRICT: a member who still holds an assignment cannot be removed
    # (the router answers 409 first; this is the backstop).
    member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="RESTRICT"), nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "phase", name="uq_project_assignments_phase"),
        CheckConstraint(STATUS_CHECK, name="ck_project_assignments_status"),
        Index("idx_project_assignments_member", "member_id"),
    )


# Prototype 4: individual tasks (many per phase), same state machine.
UNFINISHED = ("requested", "accepted", "in_progress")


class ProjectTask(WorkItemStateMixin, Base):
    __tablename__ = "project_tasks"
    KIND = "task"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    title = Column(Text, nullable=False)
    phase = Column(Text, nullable=True)  # optional label, validated against PHASES in the app
    # SET NULL (not RESTRICT): finished tasks stay as history after their
    # assignee leaves; assignee_label keeps who it was. The router refuses to
    # remove a member who still has unfinished tasks.
    member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="SET NULL"), nullable=True)
    assignee_label = Column(Text, nullable=True)
    # Where the work is discussed; notices and reminders go here, else to the brief channel.
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint(STATUS_CHECK, name="ck_project_tasks_status"),
        Index("idx_project_tasks_project_status", "project_id", "status"),
        Index("idx_project_tasks_member", "member_id"),
    )
