"""OAdev fork: skills — index, versions, bindings, syncs (prototype 11).

Fork-only revision, stacked after k010_templates_env (see k001 for the policy).
New tables only; existing tables are not altered.

Revision ID: k011_skills
Revises: k010_templates_env
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k011_skills'
down_revision = 'k010_templates_env'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_skills',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source_path', sa.Text(), nullable=False),
        sa.Column('source_repo', sa.Text(), nullable=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('title', sa.Text(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('conditions', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('on_map', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('phases', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('roles', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('tags', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('current_seq', sa.Integer(), nullable=True),
        sa.Column('origin', sa.Text(), nullable=False, server_default='sync'),
        sa.Column('archived_reason', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('workspace_id', 'source_path', name='uq_oadev_skills_path'),
        sa.CheckConstraint("status IN ('active', 'archived')", name='ck_oadev_skills_status'),
        sa.CheckConstraint("origin IN ('sync', 'manual')", name='ck_oadev_skills_origin'),
    )
    op.create_index('idx_oadev_skills_workspace_status', 'oadev_skills', ['workspace_id', 'status'])

    op.create_table(
        'oadev_skill_versions',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('skill_id', UUID(as_uuid=False), sa.ForeignKey('oadev_skills.id', ondelete='CASCADE'), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('source_commit', sa.Text(), nullable=True),
        sa.Column('content_sha256', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('frontmatter', JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('files', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('file_bodies', JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('skill_id', 'seq', name='uq_oadev_skill_versions_seq'),
    )

    op.create_table(
        'oadev_skill_bindings',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('skill_id', UUID(as_uuid=False), sa.ForeignKey('oadev_skills.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('phase', sa.Text(), nullable=True),
        sa.Column('member_id', UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='CASCADE'), nullable=True),
        sa.Column('pinned_seq', sa.Integer(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )
    op.create_index('idx_oadev_skill_bindings_project', 'oadev_skill_bindings', ['project_id'])
    op.create_index('idx_oadev_skill_bindings_skill', 'oadev_skill_bindings', ['skill_id'])

    op.create_table(
        'oadev_skill_syncs',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source_repo', sa.Text(), nullable=True),
        sa.Column('source_commit', sa.Text(), nullable=True),
        sa.Column('actor', sa.Text(), nullable=True),
        sa.Column('counts', JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('details', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )
    op.create_index('idx_oadev_skill_syncs_workspace', 'oadev_skill_syncs', ['workspace_id', 'created_at'])


def downgrade():
    op.drop_index('idx_oadev_skill_syncs_workspace', table_name='oadev_skill_syncs')
    op.drop_table('oadev_skill_syncs')
    op.drop_index('idx_oadev_skill_bindings_skill', table_name='oadev_skill_bindings')
    op.drop_index('idx_oadev_skill_bindings_project', table_name='oadev_skill_bindings')
    op.drop_table('oadev_skill_bindings')
    op.drop_table('oadev_skill_versions')
    op.drop_index('idx_oadev_skills_workspace_status', table_name='oadev_skills')
    op.drop_table('oadev_skills')
