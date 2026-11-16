"""tenancy overlay: organizations, teams, team_members, projects.org_id/team_id (#28, ADR-0001).

Additive and reversible. A default organization is seeded and every existing project is backfilled to it
before projects.org_id becomes NOT NULL. projects.team_id stays nullable. No permission logic reads these
tables yet (ADR-0002), so applying this migration changes no existing behavior.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-16
"""
import uuid

from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None

# Must equal arg.db.models.DEFAULT_ORG_ID; duplicated so the migration never depends on application code.
DEFAULT_ORG_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")


def _stamps() -> list[sa.Column]:
    return [
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    id_, created, updated = _stamps()
    op.create_table('organizations',
        sa.Column('slug', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        id_, created, updated,
        sa.PrimaryKeyConstraint('id'))
    op.create_index(op.f('ix_organizations_slug'), 'organizations', ['slug'], unique=True)

    id_, created, updated = _stamps()
    op.create_table('teams',
        sa.Column('org_id', sa.Uuid(), nullable=False),
        sa.Column('slug', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        id_, created, updated,
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('org_id', 'slug'))
    op.create_index(op.f('ix_teams_org_id'), 'teams', ['org_id'], unique=False)

    id_, created, updated = _stamps()
    op.create_table('team_members',
        sa.Column('team_id', sa.Uuid(), nullable=False),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('role', sa.Enum('team_admin', 'member', name='team_role'), nullable=False),
        id_, created, updated,
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('team_id', 'subject'))
    op.create_index(op.f('ix_team_members_team_id'), 'team_members', ['team_id'], unique=False)
    op.create_index(op.f('ix_team_members_subject'), 'team_members', ['subject'], unique=False)

    # Seed the default org, then backfill projects before tightening org_id to NOT NULL.
    orgs = sa.table('organizations', sa.column('id', sa.Uuid()), sa.column('slug', sa.String()), sa.column('name', sa.String()))
    op.bulk_insert(orgs, [{'id': DEFAULT_ORG_ID, 'slug': 'default', 'name': 'Default organization'}])

    with op.batch_alter_table('projects') as b:
        b.add_column(sa.Column('org_id', sa.Uuid(), nullable=True))
        b.add_column(sa.Column('team_id', sa.Uuid(), nullable=True))
    projects = sa.table('projects', sa.column('org_id', sa.Uuid()))
    op.execute(projects.update().values(org_id=DEFAULT_ORG_ID))
    with op.batch_alter_table('projects') as b:
        b.alter_column('org_id', existing_type=sa.Uuid(), nullable=False)
        b.create_foreign_key('fk_projects_org_id_organizations', 'organizations', ['org_id'], ['id'])
        b.create_foreign_key('fk_projects_team_id_teams', 'teams', ['team_id'], ['id'], ondelete='SET NULL')
        b.create_index('ix_projects_org_id', ['org_id'])
        b.create_index('ix_projects_team_id', ['team_id'])


def downgrade() -> None:
    with op.batch_alter_table('projects') as b:
        b.drop_index('ix_projects_team_id')
        b.drop_index('ix_projects_org_id')
        b.drop_constraint('fk_projects_team_id_teams', type_='foreignkey')
        b.drop_constraint('fk_projects_org_id_organizations', type_='foreignkey')
        b.drop_column('team_id')
        b.drop_column('org_id')
    op.drop_index(op.f('ix_team_members_subject'), table_name='team_members')
    op.drop_index(op.f('ix_team_members_team_id'), table_name='team_members')
    op.drop_table('team_members')
    sa.Enum(name='team_role').drop(op.get_bind(), checkfirst=True)
    op.drop_index(op.f('ix_teams_org_id'), table_name='teams')
    op.drop_table('teams')
    op.drop_index(op.f('ix_organizations_slug'), table_name='organizations')
    op.drop_table('organizations')
