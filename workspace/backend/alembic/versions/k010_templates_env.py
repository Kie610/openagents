"""OAdev fork: templates (project / decomposition) and execution environments (prototype 10).

Fork-only revision, stacked after k009_decomposition (see k001 for the policy).
New tables only; existing tables are not altered.

Revision ID: k010_templates_env
Revises: k009_decomposition
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k010_templates_env'
down_revision = 'k009_decomposition'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_templates',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('body', JSONB(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("kind IN ('project', 'decomposition')", name='ck_oadev_templates_kind'),
        sa.CheckConstraint("status IN ('active', 'archived')", name='ck_oadev_templates_status'),
    )
    op.create_index('idx_oadev_templates_workspace_kind', 'oadev_templates', ['workspace_id', 'kind'])

    op.create_table(
        'oadev_template_expansions',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('template_id', UUID(as_uuid=False), sa.ForeignKey('oadev_templates.id', ondelete='SET NULL'), nullable=True),
        sa.Column('template_version', sa.Integer(), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('snapshot', JSONB(), nullable=False),
        sa.Column('bindings', JSONB(), nullable=False),
        sa.Column('created', JSONB(), nullable=False),
        sa.Column('started', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('expanded_by', sa.Text(), nullable=True),
        sa.Column('expanded_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('note', sa.Text(), nullable=True),
    )
    op.create_index('idx_oadev_expansions_project', 'oadev_template_expansions', ['project_id'])

    op.create_table(
        'oadev_execution_envs',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('location', sa.Text(), nullable=True),
        sa.Column('ref', sa.Text(), nullable=True),
        sa.Column('runbook_doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='SET NULL'), nullable=True),
        sa.Column('capacity', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('in_use', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('workspace_id', 'name', name='uq_oadev_envs_name'),
        sa.CheckConstraint('capacity >= 1', name='ck_oadev_envs_capacity'),
        sa.CheckConstraint('in_use >= 0 AND in_use <= capacity', name='ck_oadev_envs_in_use'),
        sa.CheckConstraint("status IN ('active', 'archived')", name='ck_oadev_envs_status'),
    )

    op.create_table(
        'oadev_env_allocations',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('env_id', UUID(as_uuid=False), sa.ForeignKey('oadev_execution_envs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='SET NULL'), nullable=True),
        sa.Column('holder_member_id', UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='SET NULL'), nullable=True),
        sa.Column('holder_label', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('allocated_by', sa.Text(), nullable=True),
        sa.Column('allocated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('released_by', sa.Text(), nullable=True),
        sa.Column('release_reason', sa.Text(), nullable=True),
        sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('remind_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.CheckConstraint("status IN ('active', 'released')", name='ck_oadev_env_alloc_status'),
    )
    op.create_index('idx_oadev_env_alloc_env_status', 'oadev_env_allocations', ['env_id', 'status'])
    op.create_index('idx_oadev_env_alloc_task', 'oadev_env_allocations', ['task_id'])


def downgrade():
    op.drop_index('idx_oadev_env_alloc_task', table_name='oadev_env_allocations')
    op.drop_index('idx_oadev_env_alloc_env_status', table_name='oadev_env_allocations')
    op.drop_table('oadev_env_allocations')
    op.drop_table('oadev_execution_envs')
    op.drop_index('idx_oadev_expansions_project', table_name='oadev_template_expansions')
    op.drop_table('oadev_template_expansions')
    op.drop_index('idx_oadev_templates_workspace_kind', table_name='oadev_templates')
    op.drop_table('oadev_templates')
