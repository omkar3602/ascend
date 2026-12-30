"""auto_apply_decisions.resume_variant: which resume a job went out with (#177)

One new, empty column. Rows from before it stay empty: they all used the default resume.

Revision ID: 0013_decision_resume_variant
Revises: 0012_todo_position
Create Date: 2026-12-18 20:00:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0013_decision_resume_variant'
down_revision = '0012_todo_position'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('auto_apply_decisions') as batch:
        batch.add_column(sa.Column('resume_variant', sa.String(length=10), nullable=True))


def downgrade():
    with op.batch_alter_table('auto_apply_decisions') as batch:
        batch.drop_column('resume_variant')
