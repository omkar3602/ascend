"""Consolidate DreamList's manual application stages into the four board lanes."""

from alembic import op
import sqlalchemy as sa


revision = "0007_dreamlist_lanes"
down_revision = "0006_inbox_files"
branch_labels = None
depends_on = None


applications = sa.table("applications", sa.column("channel"), sa.column("status"))


def _move_statuses(old, new):
    op.execute(
        applications.update()
        .where(applications.c.channel == "manual", applications.c.status.in_(old))
        .values(status=new)
    )


def upgrade():
    _move_statuses(("saved", "tailoring"), "to_apply")
    _move_statuses(("assessment", "interviewing", "offer"), "responses")


def downgrade():
    # The original stages are still in the activity log. Use the old board's
    # first stage in each group so every card stays visible after a rollback.
    _move_statuses(("to_apply",), "saved")
    _move_statuses(("responses",), "assessment")
