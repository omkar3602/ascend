"""Tidy LinkedIn links without throwing away the part that matters.

A profile link (/in/jane) carries only tracking in its query string, so that's
dropped. A search link (/search/results/people/?keywords=Jane%20Doe%20Acme) is
*only* its query string - strip it and you're left with a generic search page -
so those keep theirs.
"""
import re

LINKEDIN_RE = re.compile(r"^https?://([a-z0-9-]+\.)?linkedin\.com/", re.I)
QUERY_PATHS = ("/search/", "/jobs/", "/sales/", "/talent/", "/recruiter/")


def tidy(raw):
    """A tidy https LinkedIn URL, "" if blank, None if it isn't a LinkedIn link."""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    url = raw if "://" in raw else f"https://{raw}"
    if not LINKEDIN_RE.match(url):
        return None
    url = re.sub(r"^http://", "https://", url, flags=re.I).split("#")[0]
    base, _, query = url.partition("?")
    path = "/" + base.split("linkedin.com/", 1)[1].lower().rstrip("/") + "/"
    if query and path.startswith(QUERY_PATHS):
        return f"{base}?{query}"                    # exactly as given: the query is the link
    return base.rstrip("/")
