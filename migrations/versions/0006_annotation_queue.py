"""annotation_queue: 영속 사람 검토 큐 + 아이템 (#56)

벤치마킹(스키마만, 런타임 의존 없음): Langfuse AnnotationQueue / AnnotationQueueItem.
담당자 배정은 별도 테이블로 두지 않는다 — 권한 원천은 members.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('annotation_queues',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('score_config_ids', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name')
    )
    op.create_index(op.f('ix_annotation_queues_project_id'), 'annotation_queues', ['project_id'], unique=False)

    op.create_table('annotation_queue_items',
    sa.Column('queue_id', sa.Uuid(), nullable=False),
    sa.Column('run_id', sa.Uuid(), nullable=False),
    sa.Column('case_id', sa.String(length=200), nullable=False),
    sa.Column('status', sa.Enum('pending', 'completed', name='annotation_status'), nullable=False),
    sa.Column('priority', sa.Float(), nullable=True),
    sa.Column('locked_by', sa.String(length=200), nullable=True),
    sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_by', sa.String(length=200), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('score', sa.Float(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['queue_id'], ['annotation_queues.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['evaluation_runs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('queue_id', 'run_id', 'case_id')
    )
    op.create_index(op.f('ix_annotation_queue_items_queue_id'), 'annotation_queue_items', ['queue_id'], unique=False)
    op.create_index(op.f('ix_annotation_queue_items_run_id'), 'annotation_queue_items', ['run_id'], unique=False)
    op.create_index(op.f('ix_annotation_queue_items_status'), 'annotation_queue_items', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_annotation_queue_items_status'), table_name='annotation_queue_items')
    op.drop_index(op.f('ix_annotation_queue_items_run_id'), table_name='annotation_queue_items')
    op.drop_index(op.f('ix_annotation_queue_items_queue_id'), table_name='annotation_queue_items')
    op.drop_table('annotation_queue_items')
    op.drop_index(op.f('ix_annotation_queues_project_id'), table_name='annotation_queues')
    op.drop_table('annotation_queues')
    # PostgreSQL 열거형은 테이블을 지워도 남는다 → 재 upgrade 충돌 방지 위해 직접 제거(tests/db 가 검증).
    op.execute('DROP TYPE IF EXISTS annotation_status')
