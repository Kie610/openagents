"""OAdev fork: document registry, versions and references (prototype 5).

Fork-only revision, stacked after k004_tasks (see k001 for the policy).
The body lives in doc_versions (decision D2); nothing upstream is touched.

Revision ID: k005_docs
Revises: k004_tasks
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k005_docs'
down_revision = 'k004_tasks'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'doc_registry',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=True),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('slug', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('format', sa.Text(), nullable=False, server_default='markdown'),
        sa.Column('tags', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('current_version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('superseded_by', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='SET NULL'), nullable=True),
        sa.Column('superseded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('superseded_by_actor', sa.Text(), nullable=True),
        sa.Column('source_kind', sa.Text(), nullable=True),
        sa.Column('source_id', sa.Text(), nullable=True),
        sa.Column('source_hash', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("kind IN ('instruction', 'reference')", name='ck_doc_registry_kind'),
        sa.CheckConstraint("status IN ('active', 'archived')", name='ck_doc_registry_status'),
        sa.CheckConstraint("format IN ('markdown', 'text')", name='ck_doc_registry_format'),
        sa.CheckConstraint('superseded_by IS NULL OR superseded_by <> id', name='ck_doc_registry_not_self'),
    )
    op.create_index('idx_doc_registry_workspace_project', 'doc_registry', ['workspace_id', 'project_id'])
    op.create_index('uq_doc_registry_slug', 'doc_registry', ['workspace_id', 'slug'], unique=True,
                    postgresql_where=sa.text('slug IS NOT NULL'))

    op.create_table(
        'doc_versions',
        sa.Column('doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('content_hash', sa.Text(), nullable=False),
        sa.Column('content_size', sa.Integer(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.PrimaryKeyConstraint('doc_id', 'version'),
    )

    op.create_table(
        'doc_references',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('from_kind', sa.Text(), nullable=False),
        sa.Column('from_id', sa.Text(), nullable=False),
        sa.Column('to_doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='CASCADE'), nullable=False),
        sa.Column('relation', sa.Text(), nullable=False, server_default='reference'),
        sa.Column('pinned_version', sa.Integer(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("from_kind IN ('project', 'task', 'assignment', 'doc', 'channel')",
                           name='ck_doc_references_from_kind'),
        sa.UniqueConstraint('from_kind', 'from_id', 'to_doc_id', 'relation', name='uq_doc_references_edge'),
    )
    op.create_index('idx_doc_references_to', 'doc_references', ['to_doc_id'])
    op.create_index('idx_doc_references_from', 'doc_references', ['from_kind', 'from_id'])


def downgrade():
    op.drop_index('idx_doc_references_from', table_name='doc_references')
    op.drop_index('idx_doc_references_to', table_name='doc_references')
    op.drop_table('doc_references')
    op.drop_table('doc_versions')
    op.drop_index('uq_doc_registry_slug', table_name='doc_registry')
    op.drop_index('idx_doc_registry_workspace_project', table_name='doc_registry')
    op.drop_table('doc_registry')
