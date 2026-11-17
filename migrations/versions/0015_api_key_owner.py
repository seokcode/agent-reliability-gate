"""api_keys owner mapping: owner_type, owner_id, org_id (#290, follow-up of #28 decision D).

Additive and reversible. Existing keys become user-owned; owner_id is backfilled from users.subject = api_keys.subject
(NULL when no such user exists); org_id is backfilled to the default organization because api_keys carry no project
link, so every pre-existing key belongs to the default org. A portable CHECK requires owner_id for team-owned keys.
Same-org validation of team ownership stays in the API (owner_id is polymorphic and has no FK).

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-17
"""
import uuid

from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None

# Must equal arg.db.models.DEFAULT_ORG_ID; duplicated so the migration never depends on application code.
DEFAULT_ORG_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")


def upgrade() -> None:
    owner_type = sa.Enum('user', 'team', name='api_key_owner_type')
    owner_type.create(op.get_bind(), checkfirst=True)
    with op.batch_alter_table('api_keys') as b:
        b.add_column(sa.Column('owner_type', sa.Enum('user', 'team', name='api_key_owner_type', create_type=False),
                               nullable=False, server_default='user'))
        b.add_column(sa.Column('owner_id', sa.Uuid(), nullable=True))
        b.add_column(sa.Column('org_id', sa.Uuid(), nullable=True))
    op.execute(sa.text(
        "UPDATE api_keys SET owner_id = (SELECT users.id FROM users WHERE users.subject = api_keys.subject)"))
    keys = sa.table('api_keys', sa.column('org_id', sa.Uuid()))
    op.execute(keys.update().values(org_id=DEFAULT_ORG_ID))      # typed bind: portable UUID storage on SQLite and PostgreSQL
    with op.batch_alter_table('api_keys') as b:
        b.alter_column('org_id', existing_type=sa.Uuid(), nullable=False)
        b.create_foreign_key('fk_api_keys_org_id_organizations', 'organizations', ['org_id'], ['id'])
        b.create_check_constraint('ck_api_keys_team_owner_id', "owner_type = 'user' OR owner_id IS NOT NULL")
        b.create_index('ix_api_keys_owner_id', ['owner_id'])
        b.create_index('ix_api_keys_org_id', ['org_id'])


def downgrade() -> None:
    with op.batch_alter_table('api_keys') as b:
        b.drop_index('ix_api_keys_org_id')
        b.drop_index('ix_api_keys_owner_id')
        b.drop_constraint('ck_api_keys_team_owner_id', type_='check')
        b.drop_constraint('fk_api_keys_org_id_organizations', type_='foreignkey')
        b.drop_column('org_id')
        b.drop_column('owner_id')
        b.drop_column('owner_type')
    sa.Enum(name='api_key_owner_type').drop(op.get_bind(), checkfirst=True)
