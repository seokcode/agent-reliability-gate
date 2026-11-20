"""llm_providers and llm_model_roles (issue #324): provider connections with encrypted API keys, and per-purpose model selection.

Additive and reversible: two new tables. The API key is stored only as ciphertext (arg/secretbox.py); nothing existing is altered.

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def _json():
    return sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), 'postgresql')


def _stamps():
    return [
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        'llm_providers', *_stamps(),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('kind', sa.String(30), nullable=False),
        sa.Column('base_url', sa.String(500), nullable=True),
        sa.Column('secret_ciphertext', sa.Text(), nullable=False),
        sa.Column('key_fingerprint', sa.String(16), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('allow_patterns', _json(), nullable=False),
        sa.Column('deny_patterns', _json(), nullable=False),
        sa.Column('models_cache', _json(), nullable=True),
        sa.Column('last_test_status', sa.String(20), nullable=True),
        sa.Column('last_test_error', sa.String(300), nullable=True),
        sa.Column('last_test_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_by', sa.String(200), nullable=False),
    )
    op.create_index('ix_llm_providers_name', 'llm_providers', ['name'], unique=True)
    op.create_table(
        'llm_model_roles', *_stamps(),
        sa.Column('role', sa.String(30), nullable=False),
        sa.Column('model_id', sa.String(200), nullable=False),
        sa.Column('provider_id', sa.Uuid(), sa.ForeignKey('llm_providers.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_by', sa.String(200), nullable=False),
        sa.UniqueConstraint('role', name='uq_llm_model_roles_role'),
    )


def downgrade() -> None:
    op.drop_table('llm_model_roles')
    op.drop_table('llm_providers')
