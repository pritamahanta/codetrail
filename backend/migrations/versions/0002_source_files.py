"""Persist source and structural metadata for each snapshot."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("snapshot_id", sa.Uuid(), sa.ForeignKey("snapshots.id"), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("functions", sa.JSON(), nullable=False),
        sa.Column("imports", sa.JSON(), nullable=False),
        sa.UniqueConstraint("snapshot_id", "path", name="uq_source_snapshot_path"),
    )
    op.create_index("ix_source_files_snapshot_id", "source_files", ["snapshot_id"])


def downgrade():
    op.drop_index("ix_source_files_snapshot_id", table_name="source_files")
    op.drop_table("source_files")
