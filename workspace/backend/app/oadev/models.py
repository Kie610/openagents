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
    BigInteger,
    Date,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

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
    # prototype 13 §11: where notifications go (task channel → this → brief); unset keeps the old behaviour
    notify_channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True)
    status = Column(Text, nullable=False, default="active", server_default="active")
    created_by = Column(Text, nullable=True)  # "human:<email>" | "openagents:<agent>" | "machine"
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=text("NOW()"))
    # U3 (k014): the repositories this project works on (["owner/name", ...]) and Kanban WIP limits ({status: n})
    repos = Column(JSONB, nullable=True)
    wip_limits = Column(JSONB, nullable=True)
    # U11-5 (k017): the icon ({emoji, color}) and the short label under it in the rail; unset = the defaults
    icon = Column(JSONB, nullable=True)
    label = Column(Text, nullable=True)
    # U16 (k018): the uncategorized channels' order (channel ids, top to bottom); unset = brief, notification, by name
    uncategorized_order = Column(JSONB, nullable=True)
    # N3 (k021): the 作業連絡 channel (agents' work instructions without a task channel; N-a) and what #通知
    # carries (N-b; unset = the defaults in app.oadev.delivery)
    work_channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True)
    notify_settings = Column(JSONB, nullable=True)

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

    # U3 (k014): the GitHub issue this task stands for ("Issue 対応タスク"); one task per issue and project
    issue_repo = Column(Text, nullable=True)     # "owner/name"
    issue_number = Column(Integer, nullable=True)
    issue_url = Column(Text, nullable=True)
    # U5 (k015): the plan for the Gantt chart; actual dates are started_at / completed_at
    planned_start = Column(Date, nullable=True)
    due_date = Column(Date, nullable=True)

    __table_args__ = (
        CheckConstraint(STATUS_CHECK, name="ck_project_tasks_status"),
        Index("idx_project_tasks_project_status", "project_id", "status"),
        Index("idx_project_tasks_member", "member_id"),
        Index("uq_project_tasks_issue", "project_id", "issue_repo", "issue_number", unique=True),
    )


# Prototype 5: document registry (T10). The body lives here, not in
# Knowledge: the current body is the doc_versions row at current_version.
# Knowledge is only recorded as an import source (source_*), never synced.
DOC_KINDS = ("instruction", "reference")
DOC_STATUSES = ("active", "archived")
DOC_FORMATS = ("markdown", "text")
REF_FROM_KINDS = ("project", "task", "assignment", "doc", "channel")


class Doc(Base):
    __tablename__ = "doc_registry"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    # NULL = shared across the workspace's projects (decision D1).
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    kind = Column(Text, nullable=False)
    title = Column(Text, nullable=False)  # mirrors the current version's title
    slug = Column(Text, nullable=True)    # optional alias, unique per workspace
    status = Column(Text, nullable=False, default="active", server_default="active")
    format = Column(Text, nullable=False, default="markdown", server_default="markdown")
    tags = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    current_version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    superseded_by = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="SET NULL"), nullable=True)
    superseded_at = Column(DateTime(timezone=True), nullable=True)
    superseded_by_actor = Column(Text, nullable=True)
    source_kind = Column(Text, nullable=True)  # knowledge | file | ... (recorded only)
    source_id = Column(Text, nullable=True)
    source_hash = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_by = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("kind IN ('instruction', 'reference')", name="ck_doc_registry_kind"),
        CheckConstraint("status IN ('active', 'archived')", name="ck_doc_registry_status"),
        CheckConstraint("format IN ('markdown', 'text')", name="ck_doc_registry_format"),
        CheckConstraint("superseded_by IS NULL OR superseded_by <> id", name="ck_doc_registry_not_self"),
        Index("idx_doc_registry_workspace_project", "workspace_id", "project_id"),
        Index("uq_doc_registry_slug", "workspace_id", "slug", unique=True,
              postgresql_where=text("slug IS NOT NULL"), sqlite_where=text("slug IS NOT NULL")),
    )


class DocVersion(Base):
    """Full body of every version (decision D3); rows are never updated."""
    __tablename__ = "doc_versions"

    doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="CASCADE"), nullable=False)
    version = Column(Integer, nullable=False)
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False)
    content_hash = Column(Text, nullable=False)  # sha256 of the UTF-8 body
    content_size = Column(Integer, nullable=False)
    note = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        PrimaryKeyConstraint("doc_id", "version"),
    )


class DocReference(Base):
    """from (project/task/assignment/doc/channel) -> doc. No FK on from_id:
    the router checks it exists in the same workspace, and referrers report
    vanished ones as missing."""
    __tablename__ = "doc_references"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    from_kind = Column(Text, nullable=False)
    from_id = Column(Text, nullable=False)
    to_doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="CASCADE"), nullable=False)
    relation = Column(Text, nullable=False, default="reference", server_default="reference")
    pinned_version = Column(Integer, nullable=True)  # NULL = always the current version
    note = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("from_kind IN ('project', 'task', 'assignment', 'doc', 'channel')",
                        name="ck_doc_references_from_kind"),
        UniqueConstraint("from_kind", "from_id", "to_doc_id", "relation", name="uq_doc_references_edge"),
        Index("idx_doc_references_to", "to_doc_id"),
        Index("idx_doc_references_from", "from_kind", "from_id"),
    )


# Prototype 6: audit log and usage records (T12).
ACTOR_KINDS = ("human", "agent", "machine", "system")


class AuditLog(Base):
    """Append-only record of what the fork's routes changed. target_id and
    project_id carry no FK on purpose: the row must outlive what it describes
    (tasks, assignments and references are deleted physically)."""
    __tablename__ = "audit_log"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), nullable=True)
    actor_kind = Column(Text, nullable=False)
    actor_ref = Column(Text, nullable=True)     # users.id for people, agent name for agents
    actor_label = Column(Text, nullable=True)   # "human:<email>" | "openagents:<agent>" | "machine" | "system:..."
    on_behalf_of = Column(Text, nullable=True)  # reserved (proxy acting for a person)
    request_id = Column(Text, nullable=True)    # groups the rows of one request
    action = Column(Text, nullable=False)       # e.g. task.accept, doc.update, reminder.sent
    target_kind = Column(Text, nullable=False)
    target_id = Column(Text, nullable=True)
    diff = Column(JSONB, nullable=True)         # {"field": [before, after]}
    reason = Column(Text, nullable=True)
    event_id = Column(Text, nullable=True)      # the EventRecord a notice went out as, when known
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("actor_kind IN ('human', 'agent', 'machine', 'system')", name="ck_audit_log_actor_kind"),
        Index("idx_audit_log_workspace_created", "workspace_id", "created_at"),
        Index("idx_audit_log_project_created", "project_id", "created_at"),
        Index("idx_audit_log_target", "target_kind", "target_id"),
    )


class UsageRecord(Base):
    """One model response's token usage, as reported by a collector (or an
    agent for itself). reasoning_tokens is a part of output_tokens;
    input_tokens excludes cache reads/writes (normalized by the reporter)."""
    __tablename__ = "usage_records"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), nullable=True)  # NULL = unassigned
    channel_id = Column(UUID(as_uuid=False), nullable=True)
    agent_name = Column(Text, nullable=False)
    model = Column(Text, nullable=True)
    session_id = Column(Text, nullable=True)
    source = Column(Text, nullable=False)       # claude-code | codex | ...
    external_id = Column(Text, nullable=False)  # idempotency key within (workspace, source)
    input_tokens = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
    output_tokens = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
    cache_read_tokens = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
    cache_write_tokens = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
    reasoning_tokens = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
    reported_cost_usd = Column(Float, nullable=True)  # the tool's own figure, if any (no price table)
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    reported_by = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "source", "external_id", name="uq_usage_records_external"),
        Index("idx_usage_records_workspace_occurred", "workspace_id", "occurred_at"),
    )


# Prototype 7: workflows (T11). Approvals live in upstream `approvals`
# (ApprovalRequest) only; a step points at its row by approval_id.
WF_RUN_STATUSES = ("running", "waiting_approval", "waiting_assignee", "completed", "aborted", "failed")
WF_STEP_STATUSES = ("active", "waiting_approval", "done", "returned", "skipped", "aborted")


class OadevWorkflowDefinition(Base):
    __tablename__ = "oadev_workflow_definitions"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    # [{key, title, phase, requires_approval, approval_floor, note}]
    steps = Column(JSONB, nullable=False)
    version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    max_returns = Column(Integer, nullable=False, default=3, server_default=text("3"))
    status = Column(Text, nullable=False, default="active", server_default="active")
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_by = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="ck_oadev_wf_definitions_status"),
        Index("idx_oadev_wf_definitions_project", "project_id"),
    )


class OadevWorkflowRun(Base):
    """One execution. `snapshot` is the definition as it was at start, so later
    edits never change a run in flight."""
    __tablename__ = "oadev_workflow_runs"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    definition_id = Column(UUID(as_uuid=False), ForeignKey("oadev_workflow_definitions.id", ondelete="SET NULL"),
                           nullable=True)
    definition_version = Column(Integer, nullable=False)
    snapshot = Column(JSONB, nullable=False)  # {name, steps, max_returns}
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True)
    status = Column(Text, nullable=False, default="running", server_default="running")
    current_step = Column(Text, nullable=True)
    return_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    note = Column(Text, nullable=True)
    started_by = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    finished_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("status IN ('running', 'waiting_approval', 'waiting_assignee', 'completed', 'aborted', 'failed')",
                        name="ck_oadev_wf_runs_status"),
        Index("idx_oadev_wf_runs_project_status", "project_id", "status"),
        Index("idx_oadev_wf_runs_channel_status", "channel_id", "status"),
    )


class OadevWorkflowStep(Base):
    """One attempt of one step: a return opens a new attempt row, so the
    history of returns stays as rows."""
    __tablename__ = "oadev_workflow_steps"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    run_id = Column(UUID(as_uuid=False), ForeignKey("oadev_workflow_runs.id", ondelete="CASCADE"), nullable=False)
    step_key = Column(Text, nullable=False)
    attempt = Column(Integer, nullable=False, default=1, server_default=text("1"))
    status = Column(Text, nullable=False, default="active", server_default="active")
    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="SET NULL"), nullable=True)
    approval_id = Column(Text, nullable=True)  # upstream approvals.id (no FK: upstream table)
    note = Column(Text, nullable=True)
    acted_by = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    finished_at = Column(DateTime(timezone=True), nullable=True)
    last_reminded_at = Column(DateTime(timezone=True), nullable=True)
    remind_count = Column(Integer, nullable=False, default=0, server_default=text("0"))

    __table_args__ = (
        UniqueConstraint("run_id", "step_key", "attempt", name="uq_oadev_wf_steps_attempt"),
        CheckConstraint("status IN ('active', 'waiting_approval', 'done', 'returned', 'skipped', 'aborted')",
                        name="ck_oadev_wf_steps_status"),
        Index("idx_oadev_wf_steps_approval", "approval_id"),
    )


# Prototype 8: turns the connector held for a workflow approval. The
# connector's own queue is in memory only (its poll cursor has moved on), so
# the backend keeps these to re-wake the agent once the gate opens.
class OadevTurnHold(Base):
    __tablename__ = "oadev_turn_holds"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    agent_name = Column(Text, nullable=False)
    event_id = Column(Text, nullable=False)        # the held message (events.id)
    run_id = Column(UUID(as_uuid=False), ForeignKey("oadev_workflow_runs.id", ondelete="SET NULL"), nullable=True)
    approval_id = Column(Text, nullable=True)      # upstream approvals.id
    held_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    released_at = Column(DateTime(timezone=True), nullable=True)
    outcome = Column(Text, nullable=True)          # resumed | discarded

    __table_args__ = (
        UniqueConstraint("agent_name", "event_id", name="uq_oadev_turn_holds_agent_event"),
        CheckConstraint("outcome IS NULL OR outcome IN ('resumed', 'discarded')", name="ck_oadev_turn_holds_outcome"),
        Index("idx_oadev_turn_holds_run_open", "run_id", "released_at"),
    )


# Prototype 9: decomposition of a task into verified sub-tasks (T11 extension).
# The parent task is left as it is (the goal); a decomposition is a plan of
# items, each answering part of the parent's requirement; an item becomes a
# prototype-4 task when the plan is confirmed; every hand-off is verified.
DECOMP_STATUSES = ("pending_confirmation", "confirmed", "rejected", "superseded")
DECOMP_CONFIRMATIONS = ("none", "agent", "person")
ITEM_STATUSES = ("planned", "active", "submitted", "accepted", "returned", "cancelled")


class OadevTaskDecomposition(Base):
    __tablename__ = "oadev_task_decompositions"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    parent_task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="RESTRICT"), nullable=False)
    version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    status = Column(Text, nullable=False, default="pending_confirmation", server_default="pending_confirmation")
    confirmation = Column(Text, nullable=False, default="none", server_default="none")
    approval_id = Column(Text, nullable=True)      # upstream approvals.id (confirmation "person")
    plan_doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="SET NULL"), nullable=True)
    note = Column(Text, nullable=True)
    max_returns = Column(Integer, nullable=False, default=3, server_default=text("3"))
    decomposed_by = Column(Text, nullable=True)
    confirmed_by = Column(Text, nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    settled_notified_at = Column(DateTime(timezone=True), nullable=True)
    # §10 (Kie): the final check of the parent once every item is settled.
    # none | agent | person; status: not_required | pending | approved | rejected
    final_check = Column(Text, nullable=False, default="none", server_default="none")
    final_status = Column(Text, nullable=True)
    final_approval_id = Column(Text, nullable=True)   # upstream approvals.id (final_check "person")
    final_checked_by = Column(Text, nullable=True)
    final_checked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("parent_task_id", "version", name="uq_oadev_decomp_parent_version"),
        CheckConstraint("final_check IN ('none', 'agent', 'person')", name="ck_oadev_decomp_final_check"),
        CheckConstraint("status IN ('pending_confirmation', 'confirmed', 'rejected', 'superseded')",
                        name="ck_oadev_decomp_status"),
        CheckConstraint("confirmation IN ('none', 'agent', 'person')", name="ck_oadev_decomp_confirmation"),
        Index("idx_oadev_decomp_approval", "approval_id"),
    )


class OadevDecompositionItem(Base):
    """One attempt of one planned sub-task. A return opens attempt+1 (same
    item_key, retry_of_item_id) with a new task; `requirement` records which
    part of the parent's requirement the item answers (parent → item → task)."""
    __tablename__ = "oadev_decomposition_items"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    decomposition_id = Column(UUID(as_uuid=False), ForeignKey("oadev_task_decompositions.id", ondelete="CASCADE"),
                              nullable=False)
    item_key = Column(Text, nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default=text("0"))
    title = Column(Text, nullable=False)
    requirement = Column(Text, nullable=True)
    phase = Column(Text, nullable=True)
    note = Column(Text, nullable=True)
    assignee_member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="SET NULL"), nullable=True)
    assignee_label = Column(Text, nullable=True)
    performer_label = Column(Text, nullable=True)   # who actually did it (e.g. a sub-agent); record only
    after_keys = Column(JSONB, nullable=True)       # U9 B-6 (k016): predecessor item keys of the same plan
    input_doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="SET NULL"), nullable=True)
    input_doc_version = Column(Integer, nullable=True)
    attempt = Column(Integer, nullable=False, default=1, server_default=text("1"))
    retry_of_item_id = Column(UUID(as_uuid=False), ForeignKey("oadev_decomposition_items.id", ondelete="SET NULL"),
                              nullable=True)
    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="SET NULL"), nullable=True)
    status = Column(Text, nullable=False, default="planned", server_default="planned")
    last_reminded_at = Column(DateTime(timezone=True), nullable=True)
    remind_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("decomposition_id", "item_key", "attempt", name="uq_oadev_decomp_item_attempt"),
        CheckConstraint("status IN ('planned', 'active', 'submitted', 'accepted', 'returned', 'cancelled')",
                        name="ck_oadev_decomp_item_status"),
        Index("idx_oadev_decomp_items_task", "task_id"),
    )


class OadevTaskVerification(Base):
    __tablename__ = "oadev_task_verifications"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    item_id = Column(UUID(as_uuid=False), ForeignKey("oadev_decomposition_items.id", ondelete="CASCADE"), nullable=False)
    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="SET NULL"), nullable=True)
    attempt = Column(Integer, nullable=False)
    verifier = Column(Text, nullable=False)
    result = Column(Text, nullable=False)
    note = Column(Text, nullable=True)
    performer_label = Column(Text, nullable=True)
    deliverable_doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="SET NULL"), nullable=True)
    deliverable_doc_version = Column(Integer, nullable=True)
    verified_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("result IN ('accepted', 'returned')", name="ck_oadev_verification_result"),
        Index("idx_oadev_verifications_item", "item_id"),
    )


# Prototype 10: templates (project / decomposition) and execution environments.
TEMPLATE_KINDS = ("project", "decomposition")


class OadevTemplate(Base):
    __tablename__ = "oadev_templates"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    kind = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    body = Column(JSONB, nullable=False)
    version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    status = Column(Text, nullable=False, default="active", server_default="active")
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_by = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        CheckConstraint("kind IN ('project', 'decomposition')", name="ck_oadev_templates_kind"),
        CheckConstraint("status IN ('active', 'archived')", name="ck_oadev_templates_status"),
        Index("idx_oadev_templates_workspace_kind", "workspace_id", "kind"),
    )


class OadevTemplateExpansion(Base):
    """A project template expanded into a new project: the body as used (roles
    resolved), the bindings, and the ids of everything it created."""
    __tablename__ = "oadev_template_expansions"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    template_id = Column(UUID(as_uuid=False), ForeignKey("oadev_templates.id", ondelete="SET NULL"), nullable=True)
    template_version = Column(Integer, nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    snapshot = Column(JSONB, nullable=False)
    bindings = Column(JSONB, nullable=False)
    created = Column(JSONB, nullable=False)
    started = Column(Integer, nullable=False, default=1, server_default=text("1"))  # 0 = start: false, not started yet
    expanded_by = Column(Text, nullable=True)
    expanded_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    note = Column(Text, nullable=True)

    __table_args__ = (Index("idx_oadev_expansions_project", "project_id"),)


class OadevExecutionEnv(Base):
    """An execution environment, separate from projects. No secrets: location
    and ref are checked on input; how to use it lives in a runbook doc."""
    __tablename__ = "oadev_execution_envs"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    kind = Column(Text, nullable=False)
    location = Column(Text, nullable=True)
    ref = Column(Text, nullable=True)
    runbook_doc_id = Column(UUID(as_uuid=False), ForeignKey("doc_registry.id", ondelete="SET NULL"), nullable=True)
    capacity = Column(Integer, nullable=False, default=1, server_default=text("1"))
    in_use = Column(Integer, nullable=False, default=0, server_default=text("0"))
    status = Column(Text, nullable=False, default="active", server_default="active")
    note = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_by = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_oadev_envs_name"),
        CheckConstraint("capacity >= 1", name="ck_oadev_envs_capacity"),
        CheckConstraint("in_use >= 0 AND in_use <= capacity", name="ck_oadev_envs_in_use"),
        CheckConstraint("status IN ('active', 'archived')", name="ck_oadev_envs_status"),
    )


class OadevEnvAllocation(Base):
    """Who uses an environment. Rows are kept after release (the history)."""
    __tablename__ = "oadev_env_allocations"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    env_id = Column(UUID(as_uuid=False), ForeignKey("oadev_execution_envs.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="SET NULL"), nullable=True)
    holder_member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="SET NULL"), nullable=True)
    holder_label = Column(Text, nullable=True)
    status = Column(Text, nullable=False, default="active", server_default="active")
    note = Column(Text, nullable=True)
    allocated_by = Column(Text, nullable=True)
    allocated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    expires_at = Column(DateTime(timezone=True), nullable=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    released_by = Column(Text, nullable=True)
    release_reason = Column(Text, nullable=True)
    last_reminded_at = Column(DateTime(timezone=True), nullable=True)
    remind_count = Column(Integer, nullable=False, default=0, server_default=text("0"))

    __table_args__ = (
        CheckConstraint("status IN ('active', 'released')", name="ck_oadev_env_alloc_status"),
        Index("idx_oadev_env_alloc_env_status", "env_id", "status"),
        Index("idx_oadev_env_alloc_task", "task_id"),
    )


# ---------------------------------------------------------------------------
# Prototype 11: skills — an index of the skill map with bodies copied per version
# ---------------------------------------------------------------------------

class OadevSkill(Base):
    """One row of the skill map (the index). The repository is the source of
    truth; sync pushes it in. phases / roles are a base-side overlay (PUT only,
    never overwritten by sync). Unique by source_path (names repeat upstream)."""
    __tablename__ = "oadev_skills"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    source_path = Column(Text, nullable=False)
    source_repo = Column(Text, nullable=True)
    name = Column(Text, nullable=False)
    title = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    when = Column("conditions", JSONB, nullable=False, default=list, server_default=text("'[]'"))  # "when" is reserved in SQL
    on_map = Column(Integer, nullable=False, default=0, server_default=text("0"))
    phases = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    roles = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    tags = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    current_seq = Column(Integer, nullable=True)
    origin = Column(Text, nullable=False, default="sync", server_default="sync")   # sync | manual
    archived_reason = Column(Text, nullable=True)   # sync (gone from the manifest) | manual (sticky)
    status = Column(Text, nullable=False, default="active", server_default="active")
    version = Column(Integer, nullable=False, default=1, server_default=text("1"))   # the row, for expected_version
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_by = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "source_path", name="uq_oadev_skills_path"),
        CheckConstraint("status IN ('active', 'archived')", name="ck_oadev_skills_status"),
        CheckConstraint("origin IN ('sync', 'manual')", name="ck_oadev_skills_origin"),
        Index("idx_oadev_skills_workspace_status", "workspace_id", "status"),
    )


class OadevSkillVersion(Base):
    """A body as synced: SKILL.md text, the other files (text up to the cap is
    kept, larger or binary only path / sha256 / size), and the content hash."""
    __tablename__ = "oadev_skill_versions"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    skill_id = Column(UUID(as_uuid=False), ForeignKey("oadev_skills.id", ondelete="CASCADE"), nullable=False)
    seq = Column(Integer, nullable=False)
    source_commit = Column(Text, nullable=True)
    content_sha256 = Column(Text, nullable=False)
    body = Column(Text, nullable=False)
    frontmatter = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'"))
    files = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))       # [{path, sha256, size, stored}]
    file_bodies = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'"))  # {path: text}
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("skill_id", "seq", name="uq_oadev_skill_versions_seq"),
    )


class OadevSkillBinding(Base):
    """A project uses a skill: whole project, a phase, a member, or both. A
    reference only; pinned_seq optionally fixes the body version."""
    __tablename__ = "oadev_skill_bindings"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    skill_id = Column(UUID(as_uuid=False), ForeignKey("oadev_skills.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    phase = Column(Text, nullable=True)
    member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="CASCADE"), nullable=True)
    pinned_seq = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        Index("idx_oadev_skill_bindings_project", "project_id"),
        Index("idx_oadev_skill_bindings_skill", "skill_id"),
    )


class OadevSkillSync(Base):
    """One sync: what came in (repo, commit) and what changed, with the details."""
    __tablename__ = "oadev_skill_syncs"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    source_repo = Column(Text, nullable=True)
    source_commit = Column(Text, nullable=True)
    actor = Column(Text, nullable=True)
    counts = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'"))
    details = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        Index("idx_oadev_skill_syncs_workspace", "workspace_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# Prototype 12: machine principals (the shared workspace token, split by use)
# ---------------------------------------------------------------------------

class OadevMachinePrincipal(Base):
    """A machine credential with a use: which requests it may make (scopes) and
    which agent names it may claim. Only the sha256 of the token is kept. At the
    edge (OadevPrincipalMiddleware) an accepted principal is handed inward as the
    workspace's current token, so no upstream comparison changes."""
    __tablename__ = "oadev_machine_principals"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    token_hash = Column(Text, nullable=False)
    token_prefix = Column(Text, nullable=False)
    scopes = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    agents = Column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    status = Column(Text, nullable=False, default="active", server_default="active")
    note = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    rotated_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by = Column(Text, nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_oadev_principals_name"),
        UniqueConstraint("token_hash", name="uq_oadev_principals_token"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_oadev_principals_status"),
    )


# ---------------------------------------------------------------------------
# Prototype 13 (U0a): threads, channel categories, task-request idempotency
# ---------------------------------------------------------------------------

class OadevThreadLink(Base):
    """A Discord-style thread: a channel branched from one post of a parent channel.
    Visibility follows the parent (resolved in access_model via app.oadev.threads);
    history is not copied (unlike the upstream fork)."""
    __tablename__ = "oadev_thread_links"

    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True)
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    parent_channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    root_event_id = Column(Text, nullable=False)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("parent_channel_id", "root_event_id", name="uq_oadev_thread_root"),
        Index("idx_oadev_thread_links_parent", "parent_channel_id"),
    )


class OadevChannelCategory(Base):
    """A project's shared folder of channels (Discord category). Not the personal thread_projects."""
    __tablename__ = "oadev_channel_categories"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default=text("0"))
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_oadev_category_name"),
    )


class OadevChannelCategoryLink(Base):
    """Which category a project channel sits in (per project: a channel may be in several projects).
    No row = the project's "uncategorized" section."""
    __tablename__ = "oadev_channel_category_links"

    project_id = Column(UUID(as_uuid=False), nullable=False)
    channel_id = Column(UUID(as_uuid=False), nullable=False)
    category_id = Column(UUID(as_uuid=False), ForeignKey("oadev_channel_categories.id", ondelete="CASCADE"), nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default=text("0"))

    __table_args__ = (
        PrimaryKeyConstraint("project_id", "channel_id"),
        ForeignKeyConstraint(["project_id", "channel_id"], ["project_channels.project_id", "project_channels.channel_id"],
                             ondelete="CASCADE", name="fk_oadev_category_link_project_channel"),
        Index("idx_oadev_category_links_category", "category_id"),
    )


class OadevTaskRequest(Base):
    """Idempotency for task creation: (project, client_request_id) → the task, with a hash of the input."""
    __tablename__ = "oadev_task_requests"

    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    client_request_id = Column(Text, nullable=False)
    request_hash = Column(Text, nullable=False)
    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        PrimaryKeyConstraint("project_id", "client_request_id"),
    )


class OadevTaskChannel(Base):
    """A channel made for a task (create_channel): its title follows the task, and it is archived when
    the task is done / declined and restored when it is reopened. Linked existing channels are not here."""
    __tablename__ = "oadev_task_channels"

    task_id = Column(UUID(as_uuid=False), ForeignKey("project_tasks.id", ondelete="CASCADE"), primary_key=True)
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))


# U21 (Kie 2026-11-29, k019): a channel's pinned posts, shared in the channel.
class OadevMessagePin(Base):
    """One post pinned in its channel. Whoever may post in the channel pins and unpins (no notice is posted);
    at most PIN_LIMIT per channel (the route checks it). event_id has no FK: events are append-only rows of the
    upstream event store, and a pin of a recalled post is dropped by the route when read."""
    __tablename__ = "oadev_message_pins"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    channel_id = Column(UUID(as_uuid=False), ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    event_id = Column(Text, nullable=False)
    pinned_by = Column(Text, nullable=False)
    pinned_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("channel_id", "event_id", name="uq_oadev_message_pins_post"),
        Index("idx_oadev_message_pins_channel", "channel_id", "pinned_at"),
    )


# U19 (Kie 2026-11-29, k020): a project's organisation — roles in a tree, each with a representative.
class OadevOrgUnit(Base):
    """One role (post) in a project's organisation chart. A role bound to a phase reads its representative from
    that phase's assignment when there is one (the assignment stays the source); otherwise from member_id, which is
    always set (a role has a representative — Kie). `handle` is what follows @ to call the role: the representative
    only is reached (T4). Depth and cycles are checked by the routes (app.oadev.org)."""
    __tablename__ = "oadev_org_units"

    id = Column(UUID(as_uuid=False), primary_key=True, default=_uuid, server_default=text("gen_random_uuid()"))
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    parent_id = Column(UUID(as_uuid=False), ForeignKey("oadev_org_units.id", ondelete="CASCADE"), nullable=True)
    name = Column(Text, nullable=False)
    handle = Column(Text, nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default=text("0"))
    phase = Column(Text, nullable=True)
    # RESTRICT: a member who represents a role cannot be removed (the router answers 409 first)
    member_id = Column(UUID(as_uuid=False), ForeignKey("project_members.id", ondelete="RESTRICT"), nullable=False)
    template_key = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, server_default=text("NOW()"))
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, server_default=text("NOW()"))

    __table_args__ = (
        UniqueConstraint("project_id", "handle", name="uq_oadev_org_units_handle"),
        Index("uq_oadev_org_units_phase", "project_id", "phase", unique=True,
              postgresql_where=text("phase IS NOT NULL"), sqlite_where=text("phase IS NOT NULL")),
        Index("idx_oadev_org_units_parent", "parent_id"),
        Index("idx_oadev_org_units_member", "member_id"),
    )
