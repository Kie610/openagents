"""OAdev fork: UI contracts — threads, channel categories, task-request idempotency (prototype 13, U0a).

Fork-only revision, stacked after k012_auth (see k001 for the policy).
New tables only; existing tables are not altered.

Revision ID: k013_ui_contracts
Revises: k012_auth
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k013_ui_contracts'
down_revision = 'k012_auth'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_thread_links',
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('parent_channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('root_event_id', sa.Text(), nullable=False),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('parent_channel_id', 'root_event_id', name='uq_oadev_thread_root'),
    )
    op.create_index('idx_oadev_thread_links_parent', 'oadev_thread_links', ['parent_channel_id'])

    op.create_table(
        'oadev_channel_categories',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('project_id', 'name', name='uq_oadev_category_name'),
    )

    op.create_table(
        'oadev_channel_category_links',
        sa.Column('project_id', UUID(as_uuid=False), nullable=False),
        sa.Column('channel_id', UUID(as_uuid=False), nullable=False),
        sa.Column('category_id', UUID(as_uuid=False), sa.ForeignKey('oadev_channel_categories.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.PrimaryKeyConstraint('project_id', 'channel_id'),
        sa.ForeignKeyConstraint(['project_id', 'channel_id'], ['project_channels.project_id', 'project_channels.channel_id'],
                                ondelete='CASCADE', name='fk_oadev_category_link_project_channel'),
    )
    op.create_index('idx_oadev_category_links_category', 'oadev_channel_category_links', ['category_id'])

    op.create_table(
        'oadev_task_requests',
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('client_request_id', sa.Text(), nullable=False),
        sa.Column('request_hash', sa.Text(), nullable=False),
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.PrimaryKeyConstraint('project_id', 'client_request_id'),
    )

    op.create_table(
        'oadev_task_channels',
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )

    # §11: the project's notification channel (nullable: existing projects keep delivering to the brief)
    op.add_column('projects', sa.Column('notify_channel_id', UUID(as_uuid=False),
                                        sa.ForeignKey('channels.id', ondelete='SET NULL'), nullable=True))


def downgrade():
    op.drop_column('projects', 'notify_channel_id')
    op.drop_table('oadev_task_channels')
    op.drop_table('oadev_task_requests')
    op.drop_index('idx_oadev_category_links_category', table_name='oadev_channel_category_links')
    op.drop_table('oadev_channel_category_links')
    op.drop_table('oadev_channel_categories')
    op.drop_index('idx_oadev_thread_links_parent', table_name='oadev_thread_links')
    op.drop_table('oadev_thread_links')
