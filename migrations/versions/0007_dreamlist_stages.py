"""dreamlist_stages: DreamList's seven stages become five (#98)

Data only: a manual card under Tailoring goes to saved ("To apply") and one
under Assessment to interviewing. Dates, resumes, notes and the history stay
as they are, and AutoApply's rows are untouched. There's no way back to tell
the folded cards apart, so downgrade does nothing; the older code reads the
five stages fine.

Revision ID: 0007_dreamlist_stages
Revises: 0006_inbox_files
Create Date: 2026-11-28 17:10:00

"""
from alembic import op


revision = '0007_dreamlist_stages'
down_revision = '0006_inbox_files'
branch_labels = None
depends_on = None


def upgrade():
    for old, new in (("tailoring", "saved"), ("assessment", "interviewing")):
        op.execute(f"UPDATE applications SET status = '{new}' WHERE channel = 'manual' AND status = '{old}'")


def downgrade():
    pass
