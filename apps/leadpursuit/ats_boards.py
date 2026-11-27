"""Label a job URL by the applicant-tracking system hosting it, for the
company page ("Greenhouse", or "Company site" for a careers site the suite
doesn't recognise). The detector is the suite's, in core/ats.py (Phase 3).
"""
from core import ats


def ats_name(url):
    if not url:
        return ats.UNKNOWN
    label = ats.board_name(url)
    return "Company site" if label == ats.UNKNOWN else label
