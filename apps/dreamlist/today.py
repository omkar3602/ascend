"""What DreamList shows on Today. Nothing yet: DreamList is built in Phase 5."""
from flask import url_for


def summary():
    return {"built": False, "url": url_for("dreamlist.index")}
