"""OAdev fork: turns held by the connector's turn gate (prototype 8).

Fork-only revision, stacked after k007_workflows (see k001 for the policy).
The delivery role itself is a pipeline mod (no table); routing decisions
are stored in events.metadata.oadev_routing.

Revision ID: k008_routing
Revises: k007_workflows
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New table only; the running release ignores it.
deployment_backward_compatible = True
revision = 'k008_routing'
down_revision = 'k007_workflows'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_turn_holds',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel_id', UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_name', sa.Text(), nullable=False),
        sa.Column('event_id', sa.Text(), nullable=False),
        sa.Column('run_id', UUID(as_uuid=False), sa.ForeignKey('oadev_workflow_runs.id', ondelete='SET NULL'), nullable=True),
        sa.Column('approval_id', sa.Text(), nullable=True),
        sa.Column('held_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('outcome', sa.Text(), nullable=True),
        sa.UniqueConstraint('agent_name', 'event_id', name='uq_oadev_turn_holds_agent_event'),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('resumed', 'discarded')", name='ck_oadev_turn_holds_outcome'),
    )
    op.create_index('idx_oadev_turn_holds_run_open', 'oadev_turn_holds', ['run_id', 'released_at'])


def downgrade():
    op.drop_index('idx_oadev_turn_holds_run_open', table_name='oadev_turn_holds')
    op.drop_table('oadev_turn_holds')
