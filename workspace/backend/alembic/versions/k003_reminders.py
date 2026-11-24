"""OAdev fork: assignment reminder state (prototype 3).

Fork-only revision, stacked after k002_assignments (see k001 for the policy).

Revision ID: k003_reminders
Revises: k002_assignments
"""
import sqlalchemy as sa
from alembic import op

# New nullable / defaulted columns on a fork-only table; the running release ignores them.
deployment_backward_compatible = True
revision = 'k003_reminders'
down_revision = 'k002_assignments'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('project_assignments', sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('project_assignments', sa.Column('remind_count', sa.Integer(), nullable=False, server_default=sa.text('0')))
    op.add_column('project_assignments', sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column('project_assignments', 'escalated_at')
    op.drop_column('project_assignments', 'remind_count')
    op.drop_column('project_assignments', 'last_reminded_at')
