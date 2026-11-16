"""org_members: organization membership for role composition (#288, ADR-0002 amendment).

Additive and reversible. The table is only read by project access when ARG_ROLE_COMPOSITION=on, so applying this
migration changes no existing behavior. The enum type is created with the table on PostgreSQL and dropped on downgrade.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-17
"""
from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('org_members',
        sa.Column('org_id', sa.Uuid(), nullable=False),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('role', sa.Enum('org_admin', 'member', name='org_role'), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('org_id', 'subject'))
    op.create_index(op.f('ix_org_members_org_id'), 'org_members', ['org_id'], unique=False)
    op.create_index(op.f('ix_org_members_subject'), 'org_members', ['subject'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_org_members_subject'), table_name='org_members')
    op.drop_index(op.f('ix_org_members_org_id'), table_name='org_members')
    op.drop_table('org_members')
    sa.Enum(name='org_role').drop(op.get_bind(), checkfirst=True)
