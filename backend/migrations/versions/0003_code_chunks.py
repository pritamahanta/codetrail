"""Store bounded, source-grounded code chunks."""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'code_chunks',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('file_id', sa.Uuid(), sa.ForeignKey('source_files.id', ondelete='CASCADE'), nullable=False),
        sa.Column('start_line', sa.Integer(), nullable=False),
        sa.Column('end_line', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('name', sa.String(500), nullable=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('chunker_version', sa.String(20), nullable=False, server_default='v1'),
        sa.UniqueConstraint('file_id', 'start_line', 'end_line', name='uq_chunk_file_range'),
        sa.CheckConstraint('start_line >= 1 AND end_line >= start_line', name='ck_chunk_lines'),
    )
    op.create_index('ix_code_chunks_file_id', 'code_chunks', ['file_id'])


def downgrade():
    op.drop_index('ix_code_chunks_file_id', table_name='code_chunks')
    op.drop_table('code_chunks')
