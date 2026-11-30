"""discovered_openings: DreamList's Discover queue (#112)

One row per opening Duet or an import brings in, waiting for Keep or Dismiss.
A new table; nothing existing changes.

Revision ID: 0009_discovered_openings
Revises: 0008_drop_run_leftovers
Create Date: 2026-11-28 22:00:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0009_discovered_openings'
down_revision = '0008_drop_run_leftovers'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('discovered_openings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('company', sa.Text(), nullable=False),
    sa.Column('role', sa.Text(), nullable=False),
    sa.Column('location', sa.Text(), nullable=True),
    sa.Column('link', sa.Text(), nullable=True),
    sa.Column('posted_at', sa.DateTime(), nullable=True),
    sa.Column('dedupe_key', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('decided_at', sa.DateTime(), nullable=True),
    sa.Column('application_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('dedupe_key', name='uq_discovered_opening_dedupe_key')
    )
    op.create_index(op.f('ix_discovered_openings_application_id'), 'discovered_openings', ['application_id'])
    op.create_index(op.f('ix_discovered_openings_day'), 'discovered_openings', ['day'])
    op.create_index(op.f('ix_discovered_openings_status'), 'discovered_openings', ['status'])


def downgrade():
    op.drop_table('discovered_openings')
