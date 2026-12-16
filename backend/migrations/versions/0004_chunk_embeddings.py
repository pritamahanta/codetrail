"""Enable pgvector and store profile-specific chunk embeddings."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('CREATE EXTENSION IF NOT EXISTS vector')
    op.create_table(
        'chunk_embeddings',
        sa.Column('chunk_id', sa.Uuid(), sa.ForeignKey('code_chunks.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('profile', sa.String(100), primary_key=True),
        sa.Column('vector', Vector(768).with_variant(sa.JSON(), 'sqlite'), nullable=False),
    )


def downgrade():
    op.drop_table('chunk_embeddings')
    # Leave the shared extension installed; other tables may depend on it.
