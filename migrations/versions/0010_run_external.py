"""evaluation_runs.external: CI 가 돌리고 결과만 올리는 실행(실행기를 부르지 않음).

executor=ci 와 job_name 없음으로 추론하면 실행기 오류로 job_name 이 비거나 noop 실행기인 경우와 구분되지 않는다(리뷰).

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-15
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('evaluation_runs', sa.Column('external', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('evaluation_runs', 'external')
