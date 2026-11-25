"""OAdev fork: audit log and token usage records (prototype 6).

Fork-only revision, stacked after k005_docs (see k001 for the policy).
audit_log.target_id / project_id carry no FK on purpose (rows outlive what
they describe). Nothing upstream is touched; no backfill (operations before
k006 are not reconstructed).

Revision ID: k006_audit
Revises: k005_docs
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k006_audit'
down_revision = 'k005_docs'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'audit_log',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), nullable=True),
        sa.Column('actor_kind', sa.Text(), nullable=False),
        sa.Column('actor_ref', sa.Text(), nullable=True),
        sa.Column('actor_label', sa.Text(), nullable=True),
        sa.Column('on_behalf_of', sa.Text(), nullable=True),
        sa.Column('request_id', sa.Text(), nullable=True),
        sa.Column('action', sa.Text(), nullable=False),
        sa.Column('target_kind', sa.Text(), nullable=False),
        sa.Column('target_id', sa.Text(), nullable=True),
        sa.Column('diff', JSONB(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('event_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('NOW()')),
        sa.CheckConstraint("actor_kind IN ('human', 'agent', 'machine', 'system')", name='ck_audit_log_actor_kind'),
    )
    op.create_index('idx_audit_log_workspace_created', 'audit_log', ['workspace_id', 'created_at'])
    op.create_index('idx_audit_log_project_created', 'audit_log', ['project_id', 'created_at'])
    op.create_index('idx_audit_log_target', 'audit_log', ['target_kind', 'target_id'])

    op.create_table(
        'usage_records',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), nullable=True),
        sa.Column('channel_id', UUID(as_uuid=False), nullable=True),
        sa.Column('agent_name', sa.Text(), nullable=False),
        sa.Column('model', sa.Text(), nullable=True),
        sa.Column('session_id', sa.Text(), nullable=True),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('external_id', sa.Text(), nullable=False),
        sa.Column('input_tokens', sa.BigInteger(), nullable=False, server_default=sa.text('0')),
        sa.Column('output_tokens', sa.BigInteger(), nullable=False, server_default=sa.text('0')),
        sa.Column('cache_read_tokens', sa.BigInteger(), nullable=False, server_default=sa.text('0')),
        sa.Column('cache_write_tokens', sa.BigInteger(), nullable=False, server_default=sa.text('0')),
        sa.Column('reasoning_tokens', sa.BigInteger(), nullable=False, server_default=sa.text('0')),
        sa.Column('reported_cost_usd', sa.Float(), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reported_by', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('workspace_id', 'source', 'external_id', name='uq_usage_records_external'),
    )
    op.create_index('idx_usage_records_workspace_occurred', 'usage_records', ['workspace_id', 'occurred_at'])


def downgrade():
    op.drop_index('idx_usage_records_workspace_occurred', table_name='usage_records')
    op.drop_table('usage_records')
    op.drop_index('idx_audit_log_target', table_name='audit_log')
    op.drop_index('idx_audit_log_project_created', table_name='audit_log')
    op.drop_index('idx_audit_log_workspace_created', table_name='audit_log')
    op.drop_table('audit_log')
