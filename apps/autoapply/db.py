"""AutoApply's tables live in jobs.db, the "autoapply" bind of the shared db (see core/db.py)."""
from core.db import db  # noqa: F401

BIND = "autoapply"
