"""What the Chrome extension saw on a posting's page -> the opening it is
(build plan Red 1c, #39). The extension only collects; everything is decided
here, so a fix for a site is Python with a test and no extension reload.

The description is core/job_reader.py's (#107), or the text you selected.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from core import ats, companies, job_feeds, job_page, job_reader
from core.models import Company

MIN_SELECTED = 200       # shorter selections are a stray click, not a description


@dataclass
class Opening:
    url: str = ""
    company: str = ""
    title: str = ""
    location: str = ""
    description: str = ""
    posted_at: datetime | None = None
    source: str = ""                 # where the description came from
    sure: bool = False               # a posting with its role and company
    why_not: list = field(default_factory=list)


def _words(text):
    return " ".join(str(text or "").split())


def _host(url):
    try:
        return (urlsplit(url or "").hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def is_linkedin(url):
    host = _host(url)
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def tidy_url(url):
    """The posting's own link: not its application form, and without utm_ tracking."""
    parts = urlsplit(url)
    if not _host(url).endswith("icims.com"):      # page_url opens iCIMS's frame, which isn't the link to keep
        parts = urlsplit(job_reader.page_url(url))
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment if "/" in parts.fragment else ""))


# --- the page's JobPosting data ------------------------------------------------

def job_postings(blocks):
    """Every schema.org JobPosting in a page's ld+json blocks."""
    found = []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(node)
            else:
                for value in node.values():
                    walk(value)
    for block in blocks or []:
        try:
            walk(json.loads(block))
        except (TypeError, ValueError, RecursionError):
            continue
    return found


def _ld_for(page):
    """The JobPosting this page is showing: the one whose title is on it. (A site that
    changes jobs without reloading leaves the last job's behind.)"""
    shown = " ".join(_words(t) for t in [page.get("title"), page.get("main_text"), *(page.get("headings") or [])]).lower()
    matches = [p for p in job_postings(page.get("ld")) if _words(job_feeds.html_to_text(str(p.get("title") or ""))).lower() in shown and p.get("title")]
    titles = {_words(p.get("title")).lower() for p in matches}
    return matches[0] if len(titles) == 1 else None


def _ld_location(posting):
    if not posting:
        return ""
    places = posting.get("jobLocation") or []
    names = []
    for place in places if isinstance(places, list) else [places]:
        if not isinstance(place, dict):
            continue
        address = place.get("address") if isinstance(place.get("address"), dict) else {}
        parts = [_words(address.get(k)) for k in ("addressLocality", "addressRegion") if isinstance(address.get(k), str)]
        name = ", ".join(p for p in parts if p) or _words(place.get("name") if isinstance(place.get("name"), str) else "")
        if name and name not in names:
            names.append(name)
    if str(posting.get("jobLocationType") or "").upper() == "TELECOMMUTE" and not names:
        names = ["Remote"]
    return "; ".join(names[:6])


def _date(value):
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d")
    except ValueError:
        return None


# --- the role ------------------------------------------------------------------

_SUFFIX = re.compile(r"\s+(?:[|–—@-]|at)\s+[^|–—@]*$")


def _title(page, ld):
    """The role, as the page shows it: a heading that's also in the page's title.
    The heading alone isn't safe ("Job Details"), nor is the title ("... - Jobs - Careers at Apple")."""
    if ld:
        return _words(job_feeds.html_to_text(str(ld.get("title"))))
    for source in (_words(page.get("og_title")), _words(page.get("title"))):
        inside = [h for h in (_words(x) for x in page.get("headings") or []) if len(h) >= 4 and h.lower() in source.lower()]
        site = _words(page.get("site_name")).lower()
        inside = [h for h in inside if h.lower() != site and not re.fullmatch(r"(?:careers|jobs)\b.*", h, re.I)]
        if inside:
            best = max(inside, key=len)
            at = source.lower().find(best.lower())
            return source[at:at + len(best)]      # the title's capitals, not a heading's SHOUTING
    title = re.sub(r"^job application for ", "", _words(page.get("og_title")) or _words(page.get("title")), flags=re.I)
    shown = _words(page.get("main_text")).lower()
    while title and title.lower() not in shown and _SUFFIX.search(title):
        title = _SUFFIX.sub("", title)
    return title if title and title.lower() in shown else ""


# --- the company ---------------------------------------------------------------

_TENANT_IN_HOST = ("myworkdayjobs.com", "eightfold.ai", "icims.com", "applytojob.com", "bamboohr.com", "breezy.hr", "recruitee.com", "avature.net")
_TENANT_IN_PATH = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "workable.com", "rippling.com", "jobvite.com", "myworkdaysite.com")


def _shared(host):
    """A host many companies' postings are on."""
    return ats.board_name(f"https://{host}") != ats.UNKNOWN or any(host.endswith(d) for d in _TENANT_IN_HOST + _TENANT_IN_PATH) \
        or host in ("google.com", "notion.site", "github.io")


def _site(host):
    parts = host.split(".")
    keep = 3 if len(parts) > 2 and parts[-2] in ("co", "com", "org", "ac", "gov") and len(parts[-1]) == 2 else 2
    return ".".join(parts[-keep:])


def tenant(url):
    """The company's name in a job site's link: "acme" in acme.wd5.myworkdayjobs.com or jobs.lever.co/acme/1, or ""."""
    host = _host(url)
    path = [p for p in urlsplit(url).path.split("/") if p]
    if any(host.endswith("." + d) for d in _TENANT_IN_HOST):
        return re.sub(r"^(?:careers|jobs|uscareers|globalcareers)\w{0,3}-", "", host.split(".")[0])
    if any(host == d or host.endswith("." + d) for d in _TENANT_IN_PATH) and path:
        if path[0] == "embed":
            return dict(parse_qsl(urlsplit(url).query)).get("for", "")
        if host.endswith("myworkdaysite.com"):
            return path[path.index("recruiting") + 1] if "recruiting" in path[:-1] else ""
        return path[0] if path[0] not in ("j", "jobs") else ""
    return ""


def _squash(name):
    return re.sub(r"[^a-z0-9]", "", companies.normalize_company_name(name))


def _target(url):
    """The target company whose careers page, or job site, this link is on, or None."""
    host, path, slug = _host(url), urlsplit(url).path.lower(), re.sub(r"[^a-z0-9]", "", tenant(url).lower())
    for company in Company.query.filter(Company.is_target).order_by(Company.id):
        if slug and slug in (_squash(company.name), _squash(company.name) + "careers"):
            return company
        careers = company.careers_url or ""
        home = _host(careers)
        if not home:
            continue
        if home == "google.com":
            if host == home and path.startswith("/about/careers"):
                return company
        elif _shared(home):
            if host == home and (any(home.endswith(d) for d in _TENANT_IN_HOST) or tenant(careers).lower() == tenant(url).lower() != ""):
                return company
        elif not _shared(host) and _site(host) == _site(home):
            return company
    return None


_SITE_WORDS = re.compile(r"\s*(?:\b(?:careers?|jobs?|job board|hiring|careers? (?:site|at)|work at|life at|candidate experience(?: (?:page|site))?)\b|\.jobs\b)\s*", re.I)


def _company(page, ld, feed, title):
    url = page["url"]
    target = _target(url)
    if target is not None:
        return target.name
    slug = tenant(url)
    names = [feed.company]
    if ld and isinstance(ld.get("hiringOrganization"), dict):
        names.append(ld["hiringOrganization"].get("name"))
    elif ld:
        names.append(ld.get("hiringOrganization"))
    heading = _words(page.get("title"))
    after = re.search(r"(?:\bat|@)\s+([^|–—@]{2,60})$", heading)
    if after and title and title.lower() in heading.lower()[:after.start() + 1]:
        names.append(after.group(1))
    site = re.sub(r"^\s*(?:at|the)\s+", "", _SITE_WORDS.sub(" ", _words(page.get("site_name"))), flags=re.I)
    unnamed = not slug and _shared(_host(url))      # a job site (Oracle) whose pages don't say whose they are: only a name we know
    names.append(slug or site)
    for name in names:
        name = _words(name) if isinstance(name, str) else ""
        if not companies.normalize_company_name(name):
            continue
        known = companies.find(name)
        if known is None and name == slug:
            known = next((c for c in Company.query if _squash(c.name) == re.sub(r"[^a-z0-9]", "", slug.lower())), None)
            name = re.sub(r"[-_]+", " ", slug).title() if slug.islower() else slug
        if known is None and unnamed and name == _words(site):
            continue
        return known.name if known is not None else name
    return ""


# --- the two ways in -------------------------------------------------------------

def read(page):
    """An Opening from what the extension collected. `sure` when nothing it needs is missing."""
    url = page["url"]
    opening = Opening(url=tidy_url(url))
    if is_linkedin(url):      # LinkedIn bans extensions that copy its pages: nothing is read there
        opening.why_not.append("Ascend doesn't read LinkedIn. Open the posting on the company's own site, or fill this in.")
        return opening
    html, main = page.get("html") or "", page.get("main_text") or ""
    ld = _ld_for(page)
    reading = job_reader.from_feed(url, html)
    fed = bool(reading.text)
    opening.title = reading.title or _title(page, ld)
    opening.company = _company(page, ld, reading, opening.title)
    opening.location = reading.location or _ld_location(ld)
    opening.posted_at = _date(reading.posted) or _date((ld or {}).get("datePosted"))
    if not fed:
        reading = job_reader.from_page(url, html, main, opening.title, reading)
    selected = job_feeds.tidy(page.get("selected"))
    if len(selected) >= MIN_SELECTED:
        opening.description, opening.source = selected, "what you selected"
    elif reading.text:
        opening.description, opening.source = reading.text, reading.source
    is_posting = fed or ld is not None or (bool(opening.description) and bool(job_reader.posting_id(url)))
    if not is_posting:
        if opening.source != "what you selected":
            opening.description = ""      # whatever this page is, its text isn't a job's
        closed = job_page.problem(main) == "the posting is closed"
        opening.why_not.append("This posting looks closed." if closed else "This doesn't look like one job's page.")
    for value, name in ((opening.title, "role"), (opening.company, "company")):
        if not value:
            opening.why_not.append(f"Couldn't read the {name}.")
    opening.sure = is_posting and bool(opening.title and opening.company)
    return opening


def typed(form):
    """An Opening from the popup's own form."""
    opening = Opening(url=tidy_url(form["url"]), company=_words(form.get("company")), title=_words(form.get("title")),
                      location=_words(form.get("location")), description=job_feeds.tidy(form.get("description")),
                      posted_at=_date(form.get("posted_at")), source="you")
    for value, name in ((companies.normalize_company_name(opening.company), "a company"), (opening.title, "a role")):
        if not value:
            opening.why_not.append(f"It needs {name}.")
    opening.sure = not opening.why_not
    return opening
