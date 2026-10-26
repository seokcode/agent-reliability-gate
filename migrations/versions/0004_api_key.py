"""api_key: 발급·만료·폐기·사용추적이 되는 CI/머신 인증 키 (#60)

벤치마킹(스키마만, 런타임 의존 없음): Langfuse ApiKey, LiteLLM VerificationToken.
사람 웹 로그인이 아니라 CI/자동화용 인증 수단이다(웹 로그인은 별도 User/Session 경로).

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-26
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('api_keys',
    sa.Column('subject', sa.String(length=200), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('display_suffix', sa.String(length=8), nullable=False),
    sa.Column('scope', sa.String(length=40), nullable=False),
    sa.Column('created_by', sa.String(length=200), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_api_keys_subject'), 'api_keys', ['subject'], unique=False)
    op.create_index(op.f('ix_api_keys_token_hash'), 'api_keys', ['token_hash'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_api_keys_token_hash'), table_name='api_keys')
    op.drop_index(op.f('ix_api_keys_subject'), table_name='api_keys')
    op.drop_table('api_keys')
    # enum 없음 → DROP TYPE 불필요.
