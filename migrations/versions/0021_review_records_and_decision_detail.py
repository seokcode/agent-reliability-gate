"""Review records and decision detail (issues #336, #329, #335, #337; 2nd verification feedback).

- human_answers: route_reason, cause, reason, model_answer, queued_at, answered_at (why it reached a human, when it was queued and
  answered, what ARG answered before the human). Existing rows read as null (unknown), not as zero wait time.
- release_decisions: detail (requires_approval, improvement, judge reliability, resolved policy digest/chain/checks) and overridden_at
  (when an approver approved). Existing rows read as null.

Additive and reversible.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None

_HA = (('route_reason', sa.String(200)), ('cause', sa.String(30)), ('reason', sa.Text()), ('model_answer', sa.String(80)),
       ('queued_at', sa.DateTime(timezone=True)), ('answered_at', sa.DateTime(timezone=True)))


def upgrade() -> None:
    for name, typ in _HA:
        op.add_column('human_answers', sa.Column(name, typ, nullable=True))
    op.add_column('release_decisions', sa.Column('detail', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True))
    op.add_column('release_decisions', sa.Column('overridden_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('release_decisions') as batch:
        batch.drop_column('overridden_at')
        batch.drop_column('detail')
    with op.batch_alter_table('human_answers') as batch:
        for name, _ in reversed(_HA):
            batch.drop_column(name)
