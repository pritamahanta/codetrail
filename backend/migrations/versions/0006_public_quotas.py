"""Persist public-use daily request budgets across restarts."""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'public_quotas',
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('action', sa.String(20), primary_key=True),
        sa.Column('scope', sa.String(64), primary_key=True),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.CheckConstraint('count >= 1', name='ck_public_quota_count'),
    )


def downgrade():
    op.drop_table('public_quotas')
