"""OAdev fork: a channel's pinned posts (U21, Kie 2026-11-29).

Revision ID: k019_message_pins
Revises: k018_uncategorized_order

One new table; nothing existing is touched:
  oadev_message_pins  (id, workspace_id, channel_id, event_id, pinned_by, pinned_at)
                      one row per pinned post, unique per (channel, post); shared in the channel
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k019_message_pins'
down_revision = 'k018_uncategorized_order'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_message_pins',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('event_id', sa.Text(), nullable=False),
        sa.Column('pinned_by', sa.Text(), nullable=False),
        sa.Column('pinned_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('channel_id', 'event_id', name='uq_oadev_message_pins_post'),
    )
    op.create_index('idx_oadev_message_pins_channel', 'oadev_message_pins', ['channel_id', 'pinned_at'])


def downgrade():
    op.drop_index('idx_oadev_message_pins_channel', table_name='oadev_message_pins')
    op.drop_table('oadev_message_pins')
