"""seen_openings: when AutoApply first saw each opening (#154)

One row per opening (normalized URL) any run has looked at. A new table;
nothing existing changes. It starts empty: the first run after the upgrade
only records, so nothing is treated as new until the run after it.

Revision ID: 0011_seen_openings
Revises: 0010_today_notes
Create Date: 2026-12-07 12:00:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0011_seen_openings'
down_revision = '0010_today_notes'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('seen_openings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('url_key', sa.Text(), nullable=False),
    sa.Column('source', sa.String(length=30), nullable=False),
    sa.Column('company', sa.Text(), nullable=True),
    sa.Column('title', sa.Text(), nullable=True),
    sa.Column('first_seen_at', sa.DateTime(), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(), nullable=False),
    sa.Column('fresh', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('url_key')
    )
    op.create_index('ix_seen_openings_source_last_seen', 'seen_openings', ['source', 'last_seen_at'])


def downgrade():
    op.drop_table('seen_openings')
