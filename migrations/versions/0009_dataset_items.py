"""dataset items: 케이스 소프트 버전 + 지문 컬럼 (#58)

설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 데이터셋 아이템 소프트 버전 스키마.
- dataset_items: (dataset_id, item_key) 중 valid_to IS NULL 인 행이 '현재 유효'(부분 유니크 인덱스).
- datasets.items_digest: 아이템 집합 재계산 지문(nullable, 백필 없음).
- datasets.approved_digest: 승인 당시 digest(변경 시 승인 무효 파생).
- evaluation_runs.dataset_digest_snapshot: run 시점 데이터셋 지문(재현성).

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table('dataset_items',
    sa.Column('dataset_id', sa.Uuid(), nullable=False),
    sa.Column('item_key', sa.String(length=200), nullable=False),
    sa.Column('input', _JSON, nullable=False),
    sa.Column('expected_output', _JSON, nullable=True),
    sa.Column('meta', _JSON, nullable=True),
    sa.Column('valid_from', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('valid_to', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.String(length=200), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['dataset_id'], ['datasets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_dataset_items_dataset_id'), 'dataset_items', ['dataset_id'], unique=False)
    op.create_index('ux_current_dataset_item', 'dataset_items', ['dataset_id', 'item_key'], unique=True,
                    sqlite_where=sa.text('valid_to IS NULL'), postgresql_where=sa.text('valid_to IS NULL'))

    op.add_column('datasets', sa.Column('items_digest', sa.String(length=64), nullable=True))
    op.add_column('datasets', sa.Column('approved_digest', sa.String(length=64), nullable=True))
    op.add_column('evaluation_runs', sa.Column('dataset_digest_snapshot', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('evaluation_runs', 'dataset_digest_snapshot')
    op.drop_column('datasets', 'approved_digest')
    op.drop_column('datasets', 'items_digest')
    op.drop_index('ux_current_dataset_item', table_name='dataset_items')
    op.drop_index(op.f('ix_dataset_items_dataset_id'), table_name='dataset_items')
    op.drop_table('dataset_items')
