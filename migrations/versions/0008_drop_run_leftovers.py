"""drop_run_leftovers: two search_runs columns nothing writes (#82)

drafts_created and step_log date from LeadPursuit's email drafting and lookups,
removed before the merge. Both were empty in every live row on Nov 28. Nothing
else changes; downgrade adds them back, empty.

Revision ID: 0008_drop_run_leftovers
Revises: 0007_dreamlist_stages
Create Date: 2026-11-28 19:30:00

"""
import sqlalchemy as sa
from alembic import op


revision = '0008_drop_run_leftovers'
down_revision = '0007_dreamlist_stages'
branch_labels = None
depends_on = None


# Plain ALTER TABLE, not batch mode: batch would rebuild search_runs, which contacts point at.
def upgrade():
    op.drop_column('search_runs', 'step_log')
    op.drop_column('search_runs', 'drafts_created')


def downgrade():
    op.add_column('search_runs', sa.Column('drafts_created', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('search_runs', sa.Column('step_log', sa.Text(), nullable=True))
