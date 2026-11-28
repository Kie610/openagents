"""OAdev fork: the order of a project's uncategorized channels (U16, Kie 2026-11-29, case B).

Revision ID: k018_uncategorized_order
Revises: k017_project_icon_label

One nullable column on projects; existing rows are untouched and mean "the automatic order" (the brief channel,
the notification channel, then by name):
  uncategorized_order  JSONB  ["<channel id>", ...] — the uncategorized channels top to bottom, as last arranged
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k018_uncategorized_order'
down_revision = 'k017_project_icon_label'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('projects', sa.Column('uncategorized_order', postgresql.JSONB(), nullable=True))


def downgrade():
    op.drop_column('projects', 'uncategorized_order')
