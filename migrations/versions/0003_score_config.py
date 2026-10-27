"""score_config: 점수 스키마 정의(숫자/범주/불리언) (#55)

설계 참고(스키마만, 런타임 의존 없음): 관측 도구의 score 설정 스키마.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-26
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('score_configs',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('data_type', sa.Enum('numeric', 'categorical', 'boolean', name='score_data_type'), nullable=False),
    sa.Column('min_value', sa.Float(), nullable=True),
    sa.Column('max_value', sa.Float(), nullable=True),
    sa.Column('categories', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_archived', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('min_value IS NULL OR max_value IS NULL OR min_value <= max_value', name='ck_score_configs_min_le_max'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name')
    )
    op.create_index(op.f('ix_score_configs_project_id'), 'score_configs', ['project_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_score_configs_project_id'), table_name='score_configs')
    op.drop_table('score_configs')
    # PostgreSQL 열거형은 테이블을 지워도 남는다 → 재 upgrade 충돌 방지 위해 직접 제거(tests/db 가 검증).
    op.execute('DROP TYPE IF EXISTS score_data_type')
