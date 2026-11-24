"""OAdev fork: project assignments (prototype 2).

Fork-only revision, stacked after k001_projects (see k001 for the policy).

Revision ID: k002_assignments
Revises: k001_projects
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New table only; the running release ignores it.
deployment_backward_compatible = True
revision = 'k002_assignments'
down_revision = 'k001_projects'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'project_assignments',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('phase', sa.Text(), nullable=False),
        sa.Column('member_id', UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('status', sa.Text(), nullable=False, server_default='requested'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('decline_reason', sa.Text(), nullable=True),
        sa.Column('requested_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('requested_by', sa.Text(), nullable=True),
        sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('responded_by', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_transition_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('project_id', 'phase', name='uq_project_assignments_phase'),
        sa.CheckConstraint(
            "status IN ('requested', 'accepted', 'declined', 'in_progress', 'done')",
            name='ck_project_assignments_status',
        ),
    )
    op.create_index('idx_project_assignments_member', 'project_assignments', ['member_id'])


def downgrade():
    op.drop_index('idx_project_assignments_member', table_name='project_assignments')
    op.drop_table('project_assignments')
