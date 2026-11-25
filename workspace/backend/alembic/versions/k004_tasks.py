"""OAdev fork: project tasks (prototype 4).

Fork-only revision, stacked after k003_reminders (see k001 for the policy).

Revision ID: k004_tasks
Revises: k003_reminders
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New table only; the running release ignores it.
deployment_backward_compatible = True
revision = 'k004_tasks'
down_revision = 'k003_reminders'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'project_tasks',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('phase', sa.Text(), nullable=True),
        sa.Column('member_id', UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='SET NULL'), nullable=True),
        sa.Column('assignee_label', sa.Text(), nullable=True),
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('status', sa.Text(), nullable=False, server_default='requested'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('decline_reason', sa.Text(), nullable=True),
        sa.Column('requested_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('requested_by', sa.Text(), nullable=True),
        sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('responded_by', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_transition_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('remind_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('requested', 'accepted', 'declined', 'in_progress', 'done')",
            name='ck_project_tasks_status',
        ),
    )
    op.create_index('idx_project_tasks_project_status', 'project_tasks', ['project_id', 'status'])
    op.create_index('idx_project_tasks_member', 'project_tasks', ['member_id'])


def downgrade():
    op.drop_index('idx_project_tasks_member', table_name='project_tasks')
    op.drop_index('idx_project_tasks_project_status', table_name='project_tasks')
    op.drop_table('project_tasks')
