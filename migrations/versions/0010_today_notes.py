"""today_notes, today_todos: Today's Notes card (#155)

Two new tables, Today's own; nothing existing changes.

Revision ID: 0010_today_notes
Revises: 0009_discovered_openings
Create Date: 2026-12-06 12:00:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0010_today_notes'
down_revision = '0009_discovered_openings'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('today_notes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('today_todos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('done_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_today_todos_done_at'), 'today_todos', ['done_at'])


def downgrade():
    op.drop_table('today_todos')
    op.drop_table('today_notes')
