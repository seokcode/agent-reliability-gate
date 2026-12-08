"""release_decisions.mode (issue #328): the policy mode in force when the decision was made (enforce | observe).

Additive and reversible: one column with a server default, so existing rows read as 'enforce' (the only behavior that existed).

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('release_decisions', sa.Column('mode', sa.String(10), nullable=False, server_default='enforce'))


def downgrade() -> None:
    op.drop_column('release_decisions', 'mode')
