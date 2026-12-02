"""A posting's description, from its job site's feed or else its page: the
suite's one reader (Phase 7, #107). AutoApply's sync uses it, and DreamList's
Chrome extension will (#39), so a fix for a site is a fix for both.

Ascend never saves the wrong thing: a text that is an application form, a
cookie notice, a closed posting or a bot check is no description at all.
"""
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from core import job_feeds, job_page

_APPLY = re.compile(r"/(?:apply|application|applyManually|autofillWithResume)/?$")


@dataclass
class Reading:
    text: str | None = None
    source: str = ""               # "Lever feed", "page", or "" with no text
    title: str = ""                # a feed's, when there was one
    location: str = ""
    posted: str = ""
    company: str = ""
    tried: list = field(default_factory=list)   # why each thing tried gave nothing

    @property
    def why_not(self):
        return "; ".join(self.tried)


def page_url(url):
    """The posting's own page: a link to its application form opens the posting instead."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = _APPLY.sub("", parts.path) if any(host == d or host.endswith("." + d) for d in (
        "lever.co", "ashbyhq.com", "workable.com", "myworkdayjobs.com", "myworkdaysite.com", "oraclecloud.com")) else parts.path
    query = parts.query
    if host.endswith(".icims.com") and "/jobs/" in path:      # iCIMS shows the posting in a frame: open the frame
        query = urlencode(dict(parse_qsl(query), in_iframe="1"))
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))


def posting_id(url):
    """The part of a link that names the posting (a number, a uuid, a Workable code), or ""."""
    parts = urlsplit(url or "")
    found = re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}|[A-Za-z]*\d{5,}|\b[0-9A-F]{10}\b", f"{parts.path}?{parts.query}")
    return max(found, key=len, default="")


def moved_on(url, final):
    """Opening `url` ended somewhere else: a closed posting's link often goes to the list of jobs."""
    wanted = posting_id(url)
    return bool(wanted) and wanted.lower() not in (final or "").lower()


def from_feed(url, html="", reading=None):
    """A Reading from the official feed, or one with no text that says why."""
    reading = reading or Reading()
    try:
        posting = job_feeds.fetch(url, html)
    except job_feeds.FeedError as exc:
        reading.tried.append(f"feed: {exc}")
        return reading
    return Reading(text=posting.text, source=f"{posting.feed} feed", title=posting.title, location=posting.location,
                   posted=posting.posted, company=posting.company, tried=reading.tried)


def from_page(url, html="", main_text="", title="", reading=None):
    """A Reading from a page that's been opened (its final address, HTML and
    main text): a feed the page leads to, else its own text if that's a job."""
    reading = reading or Reading()
    asked = any(t.startswith("feed:") and "no feed for this site" not in t for t in reading.tried)
    if not asked and job_feeds.find(url, html) is not None:
        found = from_feed(url, html, reading)
        if found.text:
            return found
        reading = found
    text = job_page.text_of(html, main_text, title)
    wrong = job_page.problem(text)
    if wrong:
        reading.tried.append(f"page: {wrong}")
        return reading
    reading.text, reading.source = text, "page"
    return reading
