"""OAdev fork: a project's organisation chart (U19, Kie 2026-11-29).

Revision ID: k020_org_units
Revises: k019_message_pins

One new table; nothing existing is touched (no backfill — an existing project gets its roles from a button):
  oadev_org_units  (id, project_id, parent_id, name, handle, position, phase, member_id, template_key, ...)
                   a role in a tree; the handle is unique per project; one role per phase
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

deployment_backward_compatible = True
revision = 'k020_org_units'
down_revision = 'k019_message_pins'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_org_units',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('project_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('parent_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('oadev_org_units.id', ondelete='CASCADE'), nullable=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('handle', sa.Text(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('phase', sa.Text(), nullable=True),
        sa.Column('member_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('template_key', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('project_id', 'handle', name='uq_oadev_org_units_handle'),
    )
    op.create_index('uq_oadev_org_units_phase', 'oadev_org_units', ['project_id', 'phase'], unique=True,
                    postgresql_where=sa.text('phase IS NOT NULL'))
    op.create_index('idx_oadev_org_units_parent', 'oadev_org_units', ['parent_id'])
    op.create_index('idx_oadev_org_units_member', 'oadev_org_units', ['member_id'])


def downgrade():
    op.drop_index('idx_oadev_org_units_member', table_name='oadev_org_units')
    op.drop_index('idx_oadev_org_units_parent', table_name='oadev_org_units')
    op.drop_index('uq_oadev_org_units_phase', table_name='oadev_org_units')
    op.drop_table('oadev_org_units')
