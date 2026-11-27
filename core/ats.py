"""Which applicant-tracking system or job board hosts a job's link.

The suite's one detector (Phase 3), replacing AutoApply's job_boards.py and
LeadPursuit's ats_boards.py, which kept two slightly different lists. A
hostname match on the domain or any subdomain of it. Only used to label
postings, so you know where a link goes before you click it; it's distinct
from a posting's source, which is where the suite found it (Simplify,
JobRight, a spreadsheet).
"""
from urllib.parse import urlparse

UNKNOWN = "Unknown"

# (domain, label), matched against the URL's hostname or any subdomain of it.
BOARDS = [
    ("greenhouse.io", "Greenhouse"),
    ("myworkdayjobs.com", "Workday"),
    ("workday.com", "Workday"),
    ("oraclecloud.com", "Oracle Cloud"),
    ("icims.com", "iCIMS"),
    ("ashbyhq.com", "Ashby"),
    ("lever.co", "Lever"),
    ("smartrecruiters.com", "SmartRecruiters"),
    ("taleo.net", "Taleo"),
    ("successfactors.com", "SuccessFactors"),
    ("jobvite.com", "Jobvite"),
    ("bamboohr.com", "BambooHR"),
    ("breezy.hr", "Breezy HR"),
    ("recruitee.com", "Recruitee"),
    ("workable.com", "Workable"),
    ("jazzhr.com", "JazzHR"),
    # JazzHR's actual posting domain (<company>.applytojob.com); jazzhr.com itself isn't used by real postings.
    ("applytojob.com", "JazzHR"),
    ("ultipro.com", "UKG/UltiPro"),
    ("phenompeople.com", "Phenom"),
    ("phenom.com", "Phenom"),
    ("rippling.com", "Rippling"),
    ("dover.com", "Dover"),
    ("linkedin.com", "LinkedIn"),
    ("indeed.com", "Indeed"),
]


def board_name(url):
    """The ATS or job board's name, or "Unknown" (a company's own careers site, or no link)."""
    if not url:
        return UNKNOWN
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return UNKNOWN
    for domain, label in BOARDS:
        if host == domain or host.endswith("." + domain):
            return label
    return UNKNOWN
