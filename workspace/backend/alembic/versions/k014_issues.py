"""OAdev fork: Issue-linked tasks, project repositories and WIP limits (U3-U4).

Revision ID: k014_issues
Revises: k013_ui_contracts

Nullable columns and one unique index only; existing rows are untouched.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

deployment_backward_compatible = True
revision = 'k014_issues'
down_revision = 'k013_ui_contracts'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('project_tasks', sa.Column('issue_repo', sa.Text(), nullable=True))
    op.add_column('project_tasks', sa.Column('issue_number', sa.Integer(), nullable=True))
    op.add_column('project_tasks', sa.Column('issue_url', sa.Text(), nullable=True))
    # one task per (project, repo, number); rows without an issue (NULLs) never collide
    op.create_index('uq_project_tasks_issue', 'project_tasks', ['project_id', 'issue_repo', 'issue_number'], unique=True)
    op.add_column('projects', sa.Column('repos', JSONB(), nullable=True))
    op.add_column('projects', sa.Column('wip_limits', JSONB(), nullable=True))


def downgrade():
    op.drop_column('projects', 'wip_limits')
    op.drop_column('projects', 'repos')
    op.drop_index('uq_project_tasks_issue', table_name='project_tasks')
    op.drop_column('project_tasks', 'issue_url')
    op.drop_column('project_tasks', 'issue_number')
    op.drop_column('project_tasks', 'issue_repo')
