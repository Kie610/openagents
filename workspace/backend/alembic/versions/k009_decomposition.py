"""OAdev fork: task decomposition, plan items and hand-off verification (prototype 9).

Fork-only revision, stacked after k008_routing (see k001 for the policy).
project_tasks is not altered: parent → item → sub-task goes through
oadev_decomposition_items.

Revision ID: k009_decomposition
Revises: k008_routing
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# New tables only; the running release ignores them.
deployment_backward_compatible = True
revision = 'k009_decomposition'
down_revision = 'k008_routing'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oadev_task_decompositions',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('workspace_id', UUID(as_uuid=False), sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', UUID(as_uuid=False), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('parent_task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('status', sa.Text(), nullable=False, server_default='pending_confirmation'),
        sa.Column('confirmation', sa.Text(), nullable=False, server_default='none'),
        sa.Column('approval_id', sa.Text(), nullable=True),
        sa.Column('plan_doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='SET NULL'), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('max_returns', sa.Integer(), nullable=False, server_default=sa.text('3')),
        sa.Column('decomposed_by', sa.Text(), nullable=True),
        sa.Column('confirmed_by', sa.Text(), nullable=True),
        sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('settled_notified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('final_check', sa.Text(), nullable=False, server_default='none'),
        sa.Column('final_status', sa.Text(), nullable=True),
        sa.Column('final_approval_id', sa.Text(), nullable=True),
        sa.Column('final_checked_by', sa.Text(), nullable=True),
        sa.Column('final_checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('parent_task_id', 'version', name='uq_oadev_decomp_parent_version'),
        sa.CheckConstraint("final_check IN ('none', 'agent', 'person')", name='ck_oadev_decomp_final_check'),
        sa.CheckConstraint("status IN ('pending_confirmation', 'confirmed', 'rejected', 'superseded')",
                           name='ck_oadev_decomp_status'),
        sa.CheckConstraint("confirmation IN ('none', 'agent', 'person')", name='ck_oadev_decomp_confirmation'),
    )
    op.create_index('idx_oadev_decomp_approval', 'oadev_task_decompositions', ['approval_id'])

    op.create_table(
        'oadev_decomposition_items',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('decomposition_id', UUID(as_uuid=False),
                  sa.ForeignKey('oadev_task_decompositions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('item_key', sa.Text(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('requirement', sa.Text(), nullable=True),
        sa.Column('phase', sa.Text(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('assignee_member_id', UUID(as_uuid=False), sa.ForeignKey('project_members.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('assignee_label', sa.Text(), nullable=True),
        sa.Column('performer_label', sa.Text(), nullable=True),
        sa.Column('input_doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='SET NULL'), nullable=True),
        sa.Column('input_doc_version', sa.Integer(), nullable=True),
        sa.Column('attempt', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('retry_of_item_id', UUID(as_uuid=False),
                  sa.ForeignKey('oadev_decomposition_items.id', ondelete='SET NULL'), nullable=True),
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='planned'),
        sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('remind_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.UniqueConstraint('decomposition_id', 'item_key', 'attempt', name='uq_oadev_decomp_item_attempt'),
        sa.CheckConstraint("status IN ('planned', 'active', 'submitted', 'accepted', 'returned', 'cancelled')",
                           name='ck_oadev_decomp_item_status'),
    )
    op.create_index('idx_oadev_decomp_items_task', 'oadev_decomposition_items', ['task_id'])

    op.create_table(
        'oadev_task_verifications',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('item_id', UUID(as_uuid=False), sa.ForeignKey('oadev_decomposition_items.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('task_id', UUID(as_uuid=False), sa.ForeignKey('project_tasks.id', ondelete='SET NULL'), nullable=True),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('verifier', sa.Text(), nullable=False),
        sa.Column('result', sa.Text(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('performer_label', sa.Text(), nullable=True),
        sa.Column('deliverable_doc_id', UUID(as_uuid=False), sa.ForeignKey('doc_registry.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('deliverable_doc_version', sa.Integer(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.CheckConstraint("result IN ('accepted', 'returned')", name='ck_oadev_verification_result'),
    )
    op.create_index('idx_oadev_verifications_item', 'oadev_task_verifications', ['item_id'])


def downgrade():
    op.drop_index('idx_oadev_verifications_item', table_name='oadev_task_verifications')
    op.drop_table('oadev_task_verifications')
    op.drop_index('idx_oadev_decomp_items_task', table_name='oadev_decomposition_items')
    op.drop_table('oadev_decomposition_items')
    op.drop_index('idx_oadev_decomp_approval', table_name='oadev_task_decompositions')
    op.drop_table('oadev_task_decompositions')
