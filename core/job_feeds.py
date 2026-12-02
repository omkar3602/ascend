"""Official feeds of the sites that host job postings (Phase 7, #107).

The same posting, as data, from the job site itself, found from the posting's
link (including one that opens the application form). Much steadier than
reading the page: no layout to break, no cookie notice, no form.

Greenhouse, Lever, Ashby and SmartRecruiters document theirs. Workday,
Workable, Oracle and Eightfold (Microsoft) are the requests their own pages
make, so they could change: any failure is a FeedError, and the caller reads
the page instead (core/job_reader.py).

A request carries the posting's id and nothing about you. One request at a
time per job site, with a pause between them, and none to that site for half an
hour after it says it has had too many.
"""
import json
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlsplit

import requests

TIMEOUT_S = 15
PAUSE_S = 0.7            # between two requests to the same job site
PAUSES = {"myworkdayjobs.com": 3, "myworkdaysite.com": 3}   # Workday limits this Mac across every company on it
PER_HOUR = {"myworkdayjobs.com": 20, "myworkdaysite.com": 20}   # our own limit, below wherever theirs is; the rest wait for a later sync
BACK_OFF_S = 30 * 60     # after a job site answers "too many requests"
KEEP_S = 120             # Ashby answers with the whole board: reuse it for the next posting on it
MAX_KEPT = 8             # boards, not more: some are several MB
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36",
           "Accept": "application/json"}

_APPLY = re.compile(r"/(?:apply|application|applyManually|autofillWithResume)/?$")
_LOCALE = re.compile(r"[a-z]{2}-[A-Z]{2}")


class FeedError(Exception):
    """No usable answer from a feed: why, in words for the log."""


@dataclass
class Posting:
    feed: str               # "Lever"
    title: str = ""
    location: str = ""
    posted: str = ""        # as the site gives it
    text: str = ""          # the description, as plain text
    company: str = ""       # its real name, from the feeds that give one


# --- html to text -------------------------------------------------------------

_BLOCKS = {"p", "div", "ul", "ol", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section", "article", "header", "hr", "dt", "dd"}
_SKIP = {"script", "style", "noscript", "template"}


def html_to_text(markup):
    """A description's HTML as plain text, a line per block. Takes it escaped
    too ("&lt;p&gt;"), which is how some feeds send it."""
    import html as html_module
    from html.parser import HTMLParser

    markup = markup or ""
    if "&lt;" in markup and not re.search(r"<(?:p|div|ul|li|br|h\d|span|strong)\b", markup, re.I):
        markup = html_module.unescape(markup)
    out, skipping = [], []

    class Parser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag in _SKIP:
                skipping.append(tag)
            elif tag in _BLOCKS:
                out.append("\n- " if tag == "li" else "\n")

        def handle_endtag(self, tag):
            if tag in _SKIP and skipping:
                skipping.pop()
            elif tag in _BLOCKS:
                out.append("\n")

        def handle_data(self, data):
            if not skipping:
                out.append(re.sub(r"\s+", " ", data))

    parser = Parser(convert_charrefs=True)
    parser.feed(markup)
    parser.close()
    return tidy("".join(out))


def tidy(text):
    """Trimmed lines, no runs of blank ones, no lone bullets."""
    lines = [" ".join(line.split()) for line in (text or "").replace("​", "").splitlines()]
    text = "\n".join("" if line in ("-", "•", "·") else line for line in lines)
    text = re.sub(r"\n- *\n+(?=\S)", "\n- ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _join(*parts):
    return tidy("\n\n".join(p for p in parts if p))


# --- asking a site, politely ----------------------------------------------------

_lock = threading.Lock()
_site_locks = {}
_last_request = {}      # site -> when
_blocked_until = {}     # site -> when
_recent = {}            # site with a limit -> when its last requests were
_kept = {}              # url -> (when, data)


def _site(host):
    """workday for every company on Workday, and so on: what the pause is per."""
    return ".".join(host.split(".")[-2:])


def get_json(url, keep=False):
    """GET a feed's JSON; FeedError for anything else. Tests replace this."""
    host = urlsplit(url).hostname or ""
    site = _site(host)
    with _lock:
        site_lock = _site_locks.setdefault(site, threading.Lock())
    with site_lock:
        now = time.monotonic()
        if keep and url in _kept and now - _kept[url][0] < KEEP_S:
            return _kept[url][1]
        if _blocked_until.get(site, 0) > now:
            raise FeedError("rate limited a moment ago")
        if site in PER_HOUR:
            _recent[site] = [t for t in _recent.get(site, []) if now - t < 3600]
            if len(_recent[site]) >= PER_HOUR[site]:
                raise FeedError("rate limited by us: enough for this hour")
            _recent[site].append(now)
        wait = _last_request.get(site, float("-inf")) + PAUSES.get(site, PAUSE_S) - now
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(url, headers=HEADERS, timeout=TIMEOUT_S)
        except requests.RequestException as exc:
            raise FeedError(f"no answer ({type(exc).__name__})") from exc
        finally:
            _last_request[site] = time.monotonic()
        if response.status_code == 429:
            _blocked_until[site] = time.monotonic() + BACK_OFF_S
            raise FeedError("rate limited")
        if response.status_code in (404, 410):
            raise FeedError("not found: probably closed")
        if response.status_code != 200:
            raise FeedError(f"answered {response.status_code}")
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise FeedError("the answer wasn't data") from exc
        if keep:
            if len(_kept) >= MAX_KEPT:
                _kept.pop(min(_kept, key=lambda u: _kept[u][0]))
            _kept[url] = (time.monotonic(), data)
        return data


# --- one function per job site: (link parts) -> Posting --------------------------

def _greenhouse(board, job_id):      # its EU boards answer here too
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs/{quote(job_id)}")
    return Posting("Greenhouse", d.get("title"), (d.get("location") or {}).get("name"),
                   d.get("first_published") or "", html_to_text(d.get("content")), d.get("company_name") or "")


def _lever(site, job_id, eu=False):
    d = get_json(f"https://{'api.eu.lever.co' if eu else 'api.lever.co'}/v0/postings/{quote(site)}/{quote(job_id)}")
    lists = [f"{x.get('text', '')}\n{html_to_text(x.get('content'))}" for x in d.get("lists") or []]
    return Posting("Lever", d.get("text"), (d.get("categories") or {}).get("location"), "",
                   _join(d.get("descriptionPlain"), *lists, d.get("additionalPlain")))


def _ashby(board, job_id):
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{quote(board)}", keep=True)   # there's no single-job feed
    job = next((j for j in d.get("jobs") or [] if j.get("id") == job_id), None)
    if job is None:
        raise FeedError("not on the company's board: closed or unlisted")
    return Posting("Ashby", job.get("title"), job.get("location"), job.get("publishedAt") or "",
                   tidy(job.get("descriptionPlain")) or html_to_text(job.get("descriptionHtml")))


def _smartrecruiters(company, job_id):
    d = get_json(f"https://api.smartrecruiters.com/v1/companies/{quote(company)}/postings/{quote(job_id)}")
    sections = ((d.get("jobAd") or {}).get("sections") or {})
    order = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
    parts = [f"{s.get('title') or ''}\n{html_to_text(s['text'])}" for s in (sections.get(k) or {} for k in order) if s.get("text")]
    place = d.get("location") or {}
    return Posting("SmartRecruiters", d.get("name"), ", ".join(x for x in (place.get("city"), place.get("region")) if x), d.get("releasedDate") or "", _join(*parts), (d.get("company") or {}).get("name") or "")


def _workable(account, code):
    path = f"accounts/{quote(account)}/jobs/{quote(code)}" if account else f"jobs/{quote(code)}"
    d = get_json(f"https://apply.workable.com/api/v2/{path}")
    place = d.get("location") or {}
    return Posting("Workable", d.get("title"), ", ".join(p for p in (place.get("city"), place.get("region")) if p),
                   d.get("published") or "", _join(*(html_to_text(d.get(k)) for k in ("description", "requirements", "benefits"))))


def _workday(host, tenant, site, path):
    d = get_json(f"https://{host}/wday/cxs/{quote(tenant)}/{quote(site)}/{quote(path, safe='/%')}").get("jobPostingInfo") or {}
    return Posting("Workday", d.get("title"), d.get("location"), d.get("startDate") or "", html_to_text(d.get("jobDescription")))


def _oracle(host, site, job_id):
    d = get_json(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                 f"&finder=ById;Id=%22{quote(job_id)}%22,siteNumber={quote(site)}")
    d = next(iter(d.get("items") or []), None)
    if d is None:
        raise FeedError("not found: probably closed")
    keys = ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr", "CorporateDescriptionStr", "OrganizationDescriptionStr")
    return Posting("Oracle", d.get("Title"), d.get("PrimaryLocation"), d.get("ExternalPostedStartDate") or "",
                   _join(*(html_to_text(d.get(k)) for k in keys)))


def _eightfold(host, domain, job_id):
    d = get_json(f"https://{host}/api/pcsx/position_details?position_id={quote(job_id)}&domain={quote(domain)}").get("data") or {}
    return Posting("Eightfold", d.get("name"), "; ".join(d.get("locations") or []), "", html_to_text(d.get("jobDescription")))


# --- which feed a link belongs to ------------------------------------------------

def _on(host, domain):
    return host == domain or host.endswith("." + domain)


def find(url, html=""):
    """A function returning this link's Posting, or None if it's on no site with
    a feed. `html`, when the page has been opened, also finds a Greenhouse job
    shown inside a company's own site (gh_jid in the link, the board's name in
    the page)."""
    try:
        parts = urlsplit(url or "")
        host = (parts.hostname or "").lower()
        path = _APPLY.sub("", parts.path)
        p = [x for x in path.split("/") if x]
        q = parse_qs(parts.query)
    except ValueError:
        return None
    try:
        return _find(host, p, q, html or "")
    except (IndexError, KeyError, ValueError):   # the site, but not a posting's link
        return None


def _find(host, p, q, html):
    if _on(host, "greenhouse.io"):
        if p[0] == "embed":
            board, job_id = q["for"][0], (q.get("token") or q.get("gh_jid"))[0]
        else:
            board, job_id = p[0], p[p.index("jobs") + 1]
        return (lambda: _greenhouse(board, job_id)) if job_id.isdigit() else None
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        site, job_id = p[0], p[1]
        return lambda: _lever(site, job_id, ".eu." in host)
    if host == "jobs.ashbyhq.com":
        from urllib.parse import unquote
        board, job_id = unquote(p[0]), p[1]
        return lambda: _ashby(board, job_id)
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com"):
        company, job_id = p[0], re.match(r"\d+|[0-9a-f-]{36}", p[1])
        return (lambda: _smartrecruiters(company, job_id.group())) if job_id else None
    if host == "apply.workable.com":
        at = p.index("j")
        account, code = (p[0] if at else None), p[at + 1]
        return lambda: _workable(account, code)
    if _on(host, "myworkdayjobs.com") or _on(host, "myworkdaysite.com"):
        p = [x for x in p if not _LOCALE.fullmatch(x)]
        if _on(host, "myworkdaysite.com"):
            at = p.index("recruiting")
            tenant, site, rest = p[at + 1], p[at + 2], p[at + 3:]
        else:
            tenant, site, rest = host.split(".")[0], p[0], p[1:]
        rest = [x for x in rest if x not in ("apply", "applyManually", "autofillWithResume")]
        if rest[0] == "details":
            rest[0] = "job"
        if rest[0] != "job" or len(rest) < 2:
            return None
        return lambda: _workday(host, tenant, site, "/".join(rest))
    if _on(host, "oraclecloud.com"):
        site, job_id = p[p.index("sites") + 1], p[p.index("job") + 1]
        return lambda: _oracle(host, site, job_id)
    if _on(host, "eightfold.ai") or host == "apply.careers.microsoft.com":
        job_id = p[p.index("job") + 1] if "job" in p else q["pid"][0]
        job_id = re.match(r"\d+", job_id).group() if re.match(r"\d+", job_id) else None
        domain = (q.get("domain") or ["microsoft.com" if "microsoft" in host else f"{host.split('.')[0]}.com"])[0]
        return (lambda: _eightfold(host, domain, job_id)) if job_id else None
    job_id = (q.get("gh_jid") or [""])[0]
    board = re.search(r"greenhouse\.io/embed/job_(?:board|app)[^\"'\s<>]*?[?&](?:amp;)?for=([\w-]+)", html)
    if not job_id and board:      # a company page with its own address for the job (Databricks)
        token = re.search(r"greenhouse\.io/embed/job_app[^\"'\s<>]*?[?&](?:amp;)?token=(\d+)", html)
        job_id = token.group(1) if token else ""
    if job_id.isdigit() and board:
        return lambda: _greenhouse(board.group(1), job_id)
    return None


def fetch(url, html=""):
    """This link's Posting from its site's feed. FeedError if there's no feed for it or it didn't answer."""
    ask = find(url, html)
    if ask is None:
        raise FeedError("no feed for this site")
    try:
        posting = ask()
    except FeedError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as exc:   # a feed that changed shape
        raise FeedError(f"an answer it couldn't read ({type(exc).__name__})") from exc
    posting.title, posting.location = " ".join((posting.title or "").split()), " ".join((posting.location or "").split())
    if len(posting.text) < 200:
        raise FeedError("no description in the answer")
    return posting
