"""Persist completed investigation responses and their evidence."""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'investigation_reports',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('snapshot_id', sa.Uuid(), sa.ForeignKey('snapshots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('question', sa.String(2000), nullable=False),
        sa.Column('status', sa.String(30), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('answered', 'insufficient_evidence', 'limit_reached')",
                           name='ck_investigation_report_status'),
    )
    op.create_index('ix_investigation_reports_snapshot_id', 'investigation_reports', ['snapshot_id'])


def downgrade():
    op.drop_index('ix_investigation_reports_snapshot_id', table_name='investigation_reports')
    op.drop_table('investigation_reports')
