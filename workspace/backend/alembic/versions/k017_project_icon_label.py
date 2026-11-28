"""OAdev fork: a project's icon and its short rail label (U11-5, Kie 2026-11-28).

Revision ID: k017_project_icon_label
Revises: k016_item_after

Two nullable columns on projects; existing rows are untouched and mean "the default":
  icon   JSONB  {"emoji": "🚀", "color": "#4752c4"} — unset: the name's initials on a colour from the name
  label  TEXT   the short text under the project's icon in the rail — unset: the start of the name
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k017_project_icon_label'
down_revision = 'k016_item_after'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('projects', sa.Column('icon', postgresql.JSONB(), nullable=True))
    op.add_column('projects', sa.Column('label', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('projects', 'label')
    op.drop_column('projects', 'icon')
