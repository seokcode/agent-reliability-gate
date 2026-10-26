"""user password: 자체 이메일/비번 로그인용 컬럼 추가 (#83)

password_hash(scrypt 자기기술 문자열, nullable)와 email_normalized(소문자/trim, unique) 추가.
테이블 추가가 아니라 컬럼 추가이므로 EXPECTED_TABLES 는 바뀌지 않는다.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-26
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('email_normalized', sa.String(length=320), nullable=True))
    op.add_column('users', sa.Column('password_hash', sa.Text(), nullable=True))
    op.create_index(op.f('ix_users_email_normalized'), 'users', ['email_normalized'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_users_email_normalized'), table_name='users')
    op.drop_column('users', 'password_hash')
    op.drop_column('users', 'email_normalized')
