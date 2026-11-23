"""OAdev fork: shared projects (prototype 1).

Fork-only revision. Policy (prototype phase): fork revisions are stacked
serially after the upstream head; when upstream adds revisions, re-parent
this chain onto the new head and recreate dev databases. Switch to merge
revisions once a long-lived database exists — never re-parent an applied
revision there (Alembic would silently skip the upstream revisions).

Revision ID: k001_projects
Revises: 100
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k001_projects'
down_revision = '100'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'projects',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('code_location', sa.Text(), nullable=True),
        sa.Column('brief_channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('workspace_id', 'name', name='uq_projects_workspace_name'),
    )
    op.create_index('idx_projects_workspace', 'projects', ['workspace_id'])

    op.create_table(
        'project_members',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('member_kind', sa.Text(), nullable=False),
        sa.Column('user_id', UUID(as_uuid=False), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=True),
        sa.Column('agent_name', sa.Text(), nullable=True),
        sa.Column('role', sa.Text(), nullable=False, server_default='member'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint(
            "(member_kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL)"
            " OR (member_kind = 'agent' AND agent_name IS NOT NULL AND user_id IS NULL)",
            name='ck_project_members_one_ref',
        ),
    )
    op.create_index('uq_project_members_user', 'project_members', ['project_id', 'user_id'], unique=True,
                    postgresql_where=sa.text('user_id IS NOT NULL'))
    op.create_index('uq_project_members_agent', 'project_members', ['project_id', 'agent_name'], unique=True,
                    postgresql_where=sa.text('agent_name IS NOT NULL'))

    op.create_table(
        'project_channels',
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.PrimaryKeyConstraint('project_id', 'channel_id'),
    )
    op.create_index('idx_project_channels_channel', 'project_channels', ['channel_id'])


def downgrade():
    op.drop_index('idx_project_channels_channel', table_name='project_channels')
    op.drop_table('project_channels')
    op.drop_index('uq_project_members_agent', table_name='project_members')
    op.drop_index('uq_project_members_user', table_name='project_members')
    op.drop_table('project_members')
    op.drop_index('idx_projects_workspace', table_name='projects')
    op.drop_table('projects')
