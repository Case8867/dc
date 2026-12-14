"""create owned AI assistant conversations and messages

Revision ID: a8c1e93f6b20
Revises: 7d9c2a61e4b8
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa


revision = 'a8c1e93f6b20'
down_revision = '7d9c2a61e4b8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'agent_conversations',
        sa.Column('id', sa.String(length=48), nullable=False),
        sa.Column('owner_id', sa.String(length=48), nullable=False),
        sa.Column('title', sa.String(length=80), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('agent_conversations', schema=None) as batch_op:
        batch_op.create_index('ix_agent_conversations_owner_id', ['owner_id'], unique=False)
        batch_op.create_index(
            'ix_agent_conversations_owner_updated', ['owner_id', 'updated_at'], unique=False
        )

    op.create_table(
        'agent_messages',
        sa.Column('id', sa.String(length=48), nullable=False),
        sa.Column('conversation_id', sa.String(length=48), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('sources_json', sa.Text(), nullable=False),
        sa.Column('knowledge_status', sa.String(length=24), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['agent_conversations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('agent_messages', schema=None) as batch_op:
        batch_op.create_index('ix_agent_messages_conversation_id', ['conversation_id'], unique=False)
        batch_op.create_index(
            'ix_agent_messages_conversation_created', ['conversation_id', 'created_at'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('agent_messages', schema=None) as batch_op:
        batch_op.drop_index('ix_agent_messages_conversation_created')
        batch_op.drop_index('ix_agent_messages_conversation_id')
    op.drop_table('agent_messages')

    with op.batch_alter_table('agent_conversations', schema=None) as batch_op:
        batch_op.drop_index('ix_agent_conversations_owner_updated')
        batch_op.drop_index('ix_agent_conversations_owner_id')
    op.drop_table('agent_conversations')
