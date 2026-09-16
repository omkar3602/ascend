"""Classify a job URL by the applicant-tracking system hosting it.

Hostname substring match, "Unknown" fallback. Only used to label openings in
the UI so the user knows where a link goes before clicking it.
"""
from urllib.parse import urlparse

ATS_DOMAINS = [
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
    ("breezy.hr", "Breezy"),
    ("recruitee.com", "Recruitee"),
    ("workable.com", "Workable"),
    ("applytojob.com", "JazzHR"),
    ("ultipro.com", "UKG"),
    ("phenom.com", "Phenom"),
    ("linkedin.com", "LinkedIn"),
    ("indeed.com", "Indeed"),
    ("rippling.com", "Rippling"),
    ("dover.com", "Dover"),
]


def ats_name(url):
    if not url:
        return "Unknown"
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return "Unknown"
    for needle, label in ATS_DOMAINS:
        if host == needle or host.endswith("." + needle):
            return label
    return "Company site"
