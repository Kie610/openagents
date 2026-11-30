"""OAdev fork: where notifications go (notify redesign N3, Kie 2026-11-30, N-a / N-b).

Revision ID: k021_notify_routing
Revises: k020_org_units

Two nullable columns on projects; nothing existing is touched (no backfill):
  work_channel_id   the project's 作業連絡 channel: work instructions to agents that have no task channel
                    (N-a, case a). Unset = made the first time one is needed.
  notify_settings   what #通知 carries ({"action", "closing", "done", "approval_result"}: bool).
                    Unset = the defaults (N-b): needs-action and close/reopen on, the rest off.
Downgrade drops both columns (the channels themselves stay, as ordinary project channels).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k021_notify_routing'
down_revision = 'k020_org_units'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('projects', sa.Column('work_channel_id', postgresql.UUID(as_uuid=False),
                                        sa.ForeignKey('channels.id', ondelete='SET NULL'), nullable=True))
    op.add_column('projects', sa.Column('notify_settings', postgresql.JSONB(), nullable=True))


def downgrade():
    op.drop_column('projects', 'notify_settings')
    op.drop_column('projects', 'work_channel_id')
