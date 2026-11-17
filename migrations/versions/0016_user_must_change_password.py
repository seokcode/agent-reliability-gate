"""users.must_change_password: force a password change after the first login with a temporary password (#313).

Additive and reversible. Existing users keep must_change_password = false, so installs that already changed (or chose)
their admin password are not locked out on upgrade. Only accounts created afterwards with a temporary password
(`arg user create-admin --require-password-change` / `--random`, and the Helm bootstrap Job) start with true.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-18
"""
from alembic import op
import sqlalchemy as sa

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users') as b:
        b.add_column(sa.Column('must_change_password', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('users') as b:
        b.drop_column('must_change_password')
