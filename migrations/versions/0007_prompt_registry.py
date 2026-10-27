"""prompt registry: 버전·라벨(production/staging) 레지스트리 + run 연결 (#57)

설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 프롬프트 레지스트리 스키마.
- prompts: (project, name, version) 유니크. body 는 불변 본문.
- prompt_labels: (project, name, label) 유니크 → 'production' 은 name 당 하나.
- evaluation_runs.prompt_version_id: nullable FK(하위호환 — 기존 문자열 prompt_id 는 그대로 둔다, 백필 없음).

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('prompts',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('config', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('tags', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('created_by', sa.String(length=200), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name', 'version')
    )
    op.create_index(op.f('ix_prompts_project_id'), 'prompts', ['project_id'], unique=False)

    op.create_table('prompt_labels',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('label', sa.String(length=60), nullable=False),
    sa.Column('prompt_id', sa.Uuid(), nullable=False),
    sa.Column('moved_by', sa.String(length=200), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['prompt_id'], ['prompts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name', 'label')
    )
    op.create_index(op.f('ix_prompt_labels_project_id'), 'prompt_labels', ['project_id'], unique=False)
    op.create_index(op.f('ix_prompt_labels_prompt_id'), 'prompt_labels', ['prompt_id'], unique=False)

    op.add_column('evaluation_runs', sa.Column('prompt_version_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_evaluation_runs_prompt_version_id_prompts'),
                          'evaluation_runs', 'prompts', ['prompt_version_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint(op.f('fk_evaluation_runs_prompt_version_id_prompts'), 'evaluation_runs', type_='foreignkey')
    op.drop_column('evaluation_runs', 'prompt_version_id')
    op.drop_index(op.f('ix_prompt_labels_prompt_id'), table_name='prompt_labels')
    op.drop_index(op.f('ix_prompt_labels_project_id'), table_name='prompt_labels')
    op.drop_table('prompt_labels')
    op.drop_index(op.f('ix_prompts_project_id'), table_name='prompts')
    op.drop_table('prompts')
