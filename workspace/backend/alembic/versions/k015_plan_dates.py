"""OAdev fork: planned start and due date of a task, for the Gantt chart (U5).

Revision ID: k015_plan_dates
Revises: k014_issues

Two nullable columns; existing rows are untouched.
"""

import sqlalchemy as sa
from alembic import op

deployment_backward_compatible = True
revision = 'k015_plan_dates'
down_revision = 'k014_issues'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('project_tasks', sa.Column('planned_start', sa.Date(), nullable=True))
    op.add_column('project_tasks', sa.Column('due_date', sa.Date(), nullable=True))


def downgrade():
    op.drop_column('project_tasks', 'due_date')
    op.drop_column('project_tasks', 'planned_start')
