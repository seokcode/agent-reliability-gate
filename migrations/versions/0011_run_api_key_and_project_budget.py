"""evaluation_runs.api_key_id (#24) and projects.monthly_budget_usd (#48).

api_key_id: which API key requested a run, for per-key usage. Nullable (session/file tokens, older runs);
ON DELETE SET NULL keeps the run record when a key row is removed.
monthly_budget_usd: optional project monthly budget checked before a cluster run starts.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-16
"""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('monthly_budget_usd', sa.Float(), nullable=True))
    with op.batch_alter_table('evaluation_runs') as b:
        b.add_column(sa.Column('api_key_id', sa.Uuid(), nullable=True))
        b.create_foreign_key('fk_evaluation_runs_api_key_id_api_keys', 'api_keys', ['api_key_id'], ['id'], ondelete='SET NULL')
        b.create_index('ix_evaluation_runs_api_key_id', ['api_key_id'])


def downgrade() -> None:
    with op.batch_alter_table('evaluation_runs') as b:
        b.drop_index('ix_evaluation_runs_api_key_id')
        b.drop_constraint('fk_evaluation_runs_api_key_id_api_keys', type_='foreignkey')
        b.drop_column('api_key_id')
    op.drop_column('projects', 'monthly_budget_usd')
