"""Assign new chats to accounts without changing existing browser ownership."""
from alembic import context, op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None

OWNER_CHECK = (
    '(user_id IS NULL AND owner_key_hash IS NOT NULL AND length(owner_key_hash) = 64) OR '
    '(user_id IS NOT NULL AND owner_key_hash IS NULL)'
)


def upgrade():
    with op.batch_alter_table('chat_sessions') as batch:
        batch.drop_constraint('ck_chat_owner_key_hash', type_='check')
        batch.add_column(sa.Column('user_id', sa.Uuid(), nullable=True))
        batch.create_foreign_key('fk_chat_sessions_user_id', 'user_accounts', ['user_id'], ['id'],
                                 ondelete='RESTRICT')
        batch.alter_column('owner_key_hash', existing_type=sa.String(64), nullable=True)
        batch.create_check_constraint('ck_chat_owner_identity', OWNER_CHECK)
        batch.create_index('ix_chat_sessions_user_updated', ['user_id', 'updated_at', 'id'])


def downgrade():
    if context.is_offline_mode():
        raise RuntimeError('Chat ownership downgrade requires a live database')
    if op.get_bind().scalar(sa.text('SELECT 1 FROM chat_sessions WHERE user_id IS NOT NULL LIMIT 1')) is not None:
        raise RuntimeError('Cannot downgrade while account-owned chats exist; preserve their privacy')
    with op.batch_alter_table('chat_sessions') as batch:
        batch.drop_index('ix_chat_sessions_user_updated')
        batch.drop_constraint('ck_chat_owner_identity', type_='check')
        batch.drop_constraint('fk_chat_sessions_user_id', type_='foreignkey')
        batch.drop_column('user_id')
        batch.alter_column('owner_key_hash', existing_type=sa.String(64), nullable=False)
        batch.create_check_constraint('ck_chat_owner_key_hash', 'length(owner_key_hash) = 64')
