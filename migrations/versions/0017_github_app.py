"""GitHub App tables (plan section 4): installations, processed webhook deliveries, classified workflow failures.

Additive and reversible: three new tables, nothing existing is altered. No tokens or private keys are stored.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-18
"""
from alembic import op
import sqlalchemy as sa

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def _stamps():
    return [
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        'github_installations', *_stamps(),
        sa.Column('installation_id', sa.BigInteger(), nullable=False),
        sa.Column('account_login', sa.String(200), nullable=False),
        sa.Column('project_id', sa.Uuid(), sa.ForeignKey('projects.id', ondelete='SET NULL'), nullable=True),
        sa.Column('suspended', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_github_installations_installation_id', 'github_installations', ['installation_id'], unique=True)
    op.create_index('ix_github_installations_project_id', 'github_installations', ['project_id'])
    op.create_table(
        'github_deliveries', *_stamps(),
        sa.Column('delivery_id', sa.String(80), nullable=False),
        sa.Column('event', sa.String(60), nullable=False),
        sa.Column('outcome', sa.String(60), nullable=False),
    )
    op.create_index('ix_github_deliveries_delivery_id', 'github_deliveries', ['delivery_id'], unique=True)
    op.create_table(
        'github_failures', *_stamps(),
        sa.Column('installation_id', sa.BigInteger(), nullable=False),
        sa.Column('project_id', sa.Uuid(), sa.ForeignKey('projects.id', ondelete='SET NULL'), nullable=True),
        sa.Column('repo_full_name', sa.String(300), nullable=False),
        sa.Column('pr_number', sa.Integer(), nullable=True),
        sa.Column('run_id', sa.BigInteger(), nullable=False),
        sa.Column('job_id', sa.BigInteger(), nullable=False),
        sa.Column('job_name', sa.String(300), nullable=False),
        sa.Column('head_sha', sa.String(64), nullable=True),
        sa.Column('label', sa.String(80), nullable=True),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('classification', sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), 'postgresql'), nullable=True),
        sa.Column('human_review_needed', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('log_masked', sa.Text(), nullable=True),
        sa.Column('comment_id', sa.BigInteger(), nullable=True),
        sa.UniqueConstraint('run_id', 'job_id', name='uq_github_failure_run_job'),
    )
    op.create_index('ix_github_failures_installation_id', 'github_failures', ['installation_id'])
    op.create_index('ix_github_failures_project_id', 'github_failures', ['project_id'])
    op.create_index('ix_github_failures_repo_full_name', 'github_failures', ['repo_full_name'])


def downgrade() -> None:
    op.drop_table('github_failures')
    op.drop_table('github_deliveries')
    op.drop_table('github_installations')
