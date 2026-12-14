"""create public knowledge document metadata

Revision ID: 7d9c2a61e4b8
Revises: 4bf4f98708a9
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa


revision = '7d9c2a61e4b8'
down_revision = '4bf4f98708a9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'knowledge_documents',
        sa.Column('id', sa.String(length=48), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=32), nullable=False),
        sa.Column('storage_name', sa.String(length=96), nullable=False),
        sa.Column('file_sha256', sa.String(length=64), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('chunk_count', sa.Integer(), nullable=False),
        sa.Column('uploaded_by', sa.String(length=48), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('storage_name'),
    )
    with op.batch_alter_table('knowledge_documents', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_knowledge_documents_category'), ['category'], unique=False)
        batch_op.create_index(batch_op.f('ix_knowledge_documents_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_knowledge_documents_file_sha256'), ['file_sha256'], unique=True)


def downgrade() -> None:
    with op.batch_alter_table('knowledge_documents', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_knowledge_documents_file_sha256'))
        batch_op.drop_index(batch_op.f('ix_knowledge_documents_created_at'))
        batch_op.drop_index(batch_op.f('ix_knowledge_documents_category'))
    op.drop_table('knowledge_documents')
