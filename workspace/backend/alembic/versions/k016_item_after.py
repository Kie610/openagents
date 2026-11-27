"""OAdev fork: the predecessors of a decomposition item, for the WBS (U9 B-6).

Revision ID: k016_item_after
Revises: k015_plan_dates

One nullable JSONB column (a list of item keys of the same plan); existing
rows are untouched and mean "no predecessors".
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k016_item_after'
down_revision = 'k015_plan_dates'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('oadev_decomposition_items', sa.Column('after_keys', postgresql.JSONB(), nullable=True))


def downgrade():
    op.drop_column('oadev_decomposition_items', 'after_keys')
