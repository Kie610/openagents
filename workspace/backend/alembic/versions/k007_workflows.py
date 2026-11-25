"""OAdev fork: workflows with approval gates (prototype 7).

Fork-only revision, stacked after k006_audit (see k001 for the policy).
Tables carry an oadev_ prefix (upstream has workflows / workflow_runs).
Approvals stay in upstream `approvals`; no fork approval table.

Revision ID: k007_workflows
Revises: k006_audit
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k007_workflows'
down_revision = 'k006_audit'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_workflow_definitions',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('steps', JSONB(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('max_returns', sa.Integer(), nullable=False, server_default=sa.text('3')),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("status IN ('active', 'archived')", name='ck_oadev_wf_definitions_status'),
    )
    op.create_index('idx_oadev_wf_definitions_project', 'oadev_workflow_definitions', ['project_id'])

    op.create_table(
        'oadev_workflow_runs',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('definition_id', UUID(as_uuid=False),
                  sa.ForeignKey('oadev_workflow_definitions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('definition_version', sa.Integer(), nullable=False),
        sa.Column('snapshot', JSONB(), nullable=False),
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='running'),
        sa.Column('current_step', sa.Text(), nullable=True),
        sa.Column('return_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('started_by', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("status IN ('running', 'waiting_approval', 'waiting_assignee', 'completed', 'aborted', 'failed')",
                           name='ck_oadev_wf_runs_status'),
    )
    op.create_index('idx_oadev_wf_runs_project_status', 'oadev_workflow_runs', ['project_id', 'status'])
    op.create_index('idx_oadev_wf_runs_channel_status', 'oadev_workflow_runs', ['channel_id', 'status'])

    op.create_table(
        'oadev_workflow_steps',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('run_id', UUID(as_uuid=False), sa.ForeignKey('oadev_workflow_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('step_key', sa.Text(), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='SET NULL'), nullable=True),
        sa.Column('approval_id', sa.Text(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('acted_by', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('remind_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.UniqueConstraint('run_id', 'step_key', 'attempt', name='uq_oadev_wf_steps_attempt'),
        sa.CheckConstraint("status IN ('active', 'waiting_approval', 'done', 'returned', 'skipped', 'aborted')",
                           name='ck_oadev_wf_steps_status'),
    )
    op.create_index('idx_oadev_wf_steps_approval', 'oadev_workflow_steps', ['approval_id'])


def downgrade():
    op.drop_index('idx_oadev_wf_steps_approval', table_name='oadev_workflow_steps')
    op.drop_table('oadev_workflow_steps')
    op.drop_index('idx_oadev_wf_runs_channel_status', table_name='oadev_workflow_runs')
    op.drop_index('idx_oadev_wf_runs_project_status', table_name='oadev_workflow_runs')
    op.drop_table('oadev_workflow_runs')
    op.drop_index('idx_oadev_wf_definitions_project', table_name='oadev_workflow_definitions')
    op.drop_table('oadev_workflow_definitions')
