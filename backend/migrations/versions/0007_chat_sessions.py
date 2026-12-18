"""Add browser-scoped chat sessions without changing existing reports."""
from alembic import context, op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'chat_sessions',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('snapshot_id', sa.Uuid(), sa.ForeignKey('snapshots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('owner_key_hash', sa.String(64), nullable=False),
        sa.Column('title', sa.String(120), nullable=False, server_default='New chat'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('id', 'snapshot_id', name='uq_chat_session_snapshot'),
        sa.CheckConstraint('length(owner_key_hash) = 64', name='ck_chat_owner_key_hash'),
    )
    op.create_index('ix_chat_sessions_snapshot_id', 'chat_sessions', ['snapshot_id'])
    op.create_index('ix_chat_sessions_owner_updated', 'chat_sessions', ['owner_key_hash', 'updated_at', 'id'])

    # Existing report IDs, results and timestamps remain untouched. Their
    # ownership is unknown, so leave chat_session_id NULL (shared history).
    # Batch mode also supports the portable SQLite migration tests.
    with op.batch_alter_table('investigation_reports') as batch:
        batch.add_column(sa.Column('chat_session_id', sa.Uuid(), nullable=True))
        batch.create_foreign_key('fk_investigation_chat_snapshot', 'chat_sessions',
                                 ['chat_session_id', 'snapshot_id'], ['id', 'snapshot_id'],
                                 ondelete='CASCADE')
        batch.create_index('ix_investigation_reports_chat_created', ['chat_session_id', 'created_at', 'id'])


def downgrade():
    # Never implicitly turn browser-owned reports into public legacy reports.
    if context.is_offline_mode():
        raise RuntimeError('Chat session downgrade requires a live database for the ownership check')
    if op.get_bind().scalar(sa.text('SELECT 1 FROM chat_sessions LIMIT 1')) is not None:
        raise RuntimeError('Cannot downgrade while chat sessions exist; preserve their ownership and reports')
    # With no owned sessions, removing the grouping column preserves legacy reports.
    with op.batch_alter_table('investigation_reports') as batch:
        batch.drop_index('ix_investigation_reports_chat_created')
        batch.drop_constraint('fk_investigation_chat_snapshot', type_='foreignkey')
        batch.drop_column('chat_session_id')
    op.drop_index('ix_chat_sessions_owner_updated', table_name='chat_sessions')
    op.drop_index('ix_chat_sessions_snapshot_id', table_name='chat_sessions')
    op.drop_table('chat_sessions')
