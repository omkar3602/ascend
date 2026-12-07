"""today_todos.position: the order of Today's todos (#160)

One new column. It's filled from the order the list showed before (oldest first),
so nothing moves on upgrade.

Revision ID: 0012_todo_position
Revises: 0011_seen_openings
Create Date: 2026-12-07 18:00:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0012_todo_position'
down_revision = '0011_seen_openings'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('today_todos') as batch:
        batch.add_column(sa.Column('position', sa.Integer(), nullable=True))
    # Oldest first, as the list showed it; ids only ever go up, so id order is that order.
    op.execute("UPDATE today_todos SET position = id")


def downgrade():
    with op.batch_alter_table('today_todos') as batch:
        batch.drop_column('position')
