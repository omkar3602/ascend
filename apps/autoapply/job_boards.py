"""A job's application URL -> the ATS or job board hosting it (Greenhouse,
Workday, etc.), distinct from `Job.source`, which is which of *our* tabs
(jobright, simplify, zapplyjobs, speedyapply) the listing was pulled from. "Unknown" for company-run
career sites. The detector is the suite's, in core/ats.py (Phase 3).
"""
from core.ats import board_name as job_board_name  # noqa: F401
