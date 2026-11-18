"""human_answers: human-confirmed reference answers reused across runs (plan 5.3 / 2-5).

Additive and reversible: one new table. Stores log/node digests and the chosen label, never the log text.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-18
"""
from alembic import op
import sqlalchemy as sa

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'human_answers',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('project_id', sa.Uuid(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('log_digest', sa.String(64), nullable=False),
        sa.Column('node_digest', sa.String(64), nullable=False, server_default=''),
        sa.Column('answer', sa.String(80), nullable=False),
        sa.Column('answered_by', sa.String(200), nullable=False),
        sa.UniqueConstraint('project_id', 'log_digest', 'node_digest', name='uq_human_answer_key'),
    )
    op.create_index('ix_human_answers_project_id', 'human_answers', ['project_id'])


def downgrade() -> None:
    op.drop_table('human_answers')
