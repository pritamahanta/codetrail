"""Repository identity and commit-specific indexing state."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "repositories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner", "name", name="uq_repository_owner_name"),
    )
    op.create_table(
        "snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("repository_id", sa.Uuid(), sa.ForeignKey("repositories.id"), nullable=False),
        sa.Column("commit_sha", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("error", sa.String(2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("repository_id", "commit_sha", name="uq_snapshot_repository_commit"),
        sa.CheckConstraint("status IN ('pending', 'indexing', 'ready', 'failed')", name="ck_snapshot_status"),
    )
    op.create_index("ix_snapshots_repository_id", "snapshots", ["repository_id"])


def downgrade():
    op.drop_index("ix_snapshots_repository_id", table_name="snapshots")
    op.drop_table("snapshots")
    op.drop_table("repositories")
