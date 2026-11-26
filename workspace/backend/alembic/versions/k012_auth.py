"""OAdev fork: machine principals (prototype 12).

Fork-only revision, stacked after k011_skills (see k001 for the policy).
New table only; existing tables are not altered.

Revision ID: k012_auth
Revises: k011_skills
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

# New table only; the running release ignores it.
deployment_backward_compatible = True
revision = 'k012_auth'
down_revision = 'k011_skills'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_machine_principals',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('token_prefix', sa.Text(), nullable=False),
        sa.Column('scopes', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('agents', JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('status', sa.Text(), nullable=False, server_default='active'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_by', sa.Text(), nullable=True),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('workspace_id', 'name', name='uq_oadev_principals_name'),
        sa.UniqueConstraint('token_hash', name='uq_oadev_principals_token'),
        sa.CheckConstraint("status IN ('active', 'revoked')", name='ck_oadev_principals_status'),
    )


def downgrade():
    op.drop_table('oadev_machine_principals')
