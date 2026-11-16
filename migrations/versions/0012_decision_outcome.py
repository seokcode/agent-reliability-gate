"""release_decisions.outcome* — human false-positive / false-negative marking (#183).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-16
"""
from alembic import op
import sqlalchemy as sa

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('release_decisions') as b:
        b.add_column(sa.Column('outcome', sa.String(length=20), nullable=True))
        b.add_column(sa.Column('outcome_by', sa.String(length=200), nullable=True))
        b.add_column(sa.Column('outcome_note', sa.Text(), nullable=True))
        b.add_column(sa.Column('outcome_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('release_decisions') as b:
        for c in ('outcome_at', 'outcome_note', 'outcome_by', 'outcome'):
            b.drop_column(c)
