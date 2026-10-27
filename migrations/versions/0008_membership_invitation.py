"""membership invitation: 이메일 초대 → 수락 시 Member 생성 (#59)

설계 참고(스키마만, 런타임 의존 없음): 관측·게이트웨이 계열 도구의 멤버십 초대 스키마.
- membership_invitations: 토큰 해시만 저장(평문 미저장). 상태는 (accepted_at, revoked_at, expires_at) 파생.
- ux_active_invitation: accepted_at·revoked_at 둘 다 NULL 인 행에만 거는 부분 유니크 (project_id, email).
- role 은 기존 member_role enum 을 재사용한다(PostgreSQL 에서 타입 중복 생성 금지 → create_type=False).

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

# 기존 member_role enum 재사용(새로 CREATE TYPE 하지 않는다)
member_role = sa.Enum('viewer', 'evaluator', 'approver', 'admin', name='member_role', create_type=False)


def upgrade() -> None:
    op.create_table('membership_invitations',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('role', member_role, nullable=False),
    sa.Column('invited_by', sa.String(length=200), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('accepted_by', sa.String(length=200), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_membership_invitations_project_id'), 'membership_invitations', ['project_id'], unique=False)
    op.create_index(op.f('ix_membership_invitations_token_hash'), 'membership_invitations', ['token_hash'], unique=True)
    # 활성 초대 유일성: 미수락·미취소 행에만 적용되는 부분 유니크 인덱스(양 방언)
    op.create_index('ux_active_invitation', 'membership_invitations', ['project_id', 'email'], unique=True,
                    sqlite_where=sa.text('accepted_at IS NULL AND revoked_at IS NULL'),
                    postgresql_where=sa.text('accepted_at IS NULL AND revoked_at IS NULL'))


def downgrade() -> None:
    op.drop_index('ux_active_invitation', table_name='membership_invitations')
    op.drop_index(op.f('ix_membership_invitations_token_hash'), table_name='membership_invitations')
    op.drop_index(op.f('ix_membership_invitations_project_id'), table_name='membership_invitations')
    op.drop_table('membership_invitations')
