"""notification_channels and notification_outbox (issue #323): webhook channels with encrypted URLs, and the delivery outbox.

Additive and reversible: two new tables. The webhook URL is stored only as ciphertext (arg/secretbox.py); nothing existing is altered.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def _stamps():
    return [
        sa.Column('id', sa.Uuid(), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        'notification_channels', *_stamps(),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('kind', sa.String(30), nullable=False),
        sa.Column('secret_ciphertext', sa.Text(), nullable=False),
        sa.Column('url_masked', sa.String(200), nullable=False),
        sa.Column('url_fingerprint', sa.String(16), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('events', _json(), nullable=False),
        sa.Column('last_delivery_status', sa.String(20), nullable=True),
        sa.Column('last_delivery_http', sa.Integer(), nullable=True),
        sa.Column('last_delivery_error', sa.String(300), nullable=True),
        sa.Column('last_delivery_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_by', sa.String(200), nullable=False),
    )
    op.create_index('ix_notification_channels_name', 'notification_channels', ['name'], unique=True)
    op.create_table(
        'notification_outbox', *_stamps(),
        sa.Column('channel_id', sa.Uuid(), sa.ForeignKey('notification_channels.id', ondelete='CASCADE'), nullable=False),
        sa.Column('event', sa.String(60), nullable=False),
        sa.Column('dedup_key', sa.String(200), nullable=True),
        sa.Column('payload', _json(), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('error', sa.String(300), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_notification_outbox_due', 'notification_outbox', ['status', 'next_attempt_at'])
    op.create_index('ix_notification_outbox_dedup', 'notification_outbox', ['channel_id', 'dedup_key'])


def downgrade() -> None:
    op.drop_table('notification_outbox')
    op.drop_table('notification_channels')
