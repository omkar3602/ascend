"""Read one job posting URL into the fields the tailor and drafter need.

Used for openings that arrive as bare links (spreadsheet imports). Two ways
to get the text, tried in order:

  1. Workday boards expose the posting as JSON at a predictable URL, and
     their HTML page is a JavaScript shell that shows nothing but "Loading"
     until the app boots - so for `*.myworkdayjobs.com` links the JSON is
     both faster and the only reliable source.
  2. Everything else is loaded in headless Chrome. Known ATS boards get a
     wait on their description element (same selector list auto-apply's
     scraper uses); unknown pages wait for the network to go quiet. A page
     that still reads like a loading shell gets one longer retry.

The text then goes to the model to turn into a strict OpeningDetails.
"""
import logging
import re
from urllib.parse import urlparse

import requests

from services import browser, llm
from services.llm_schema import OpeningDetails

log = logging.getLogger(__name__)

PAGE_LOAD_TIMEOUT_MS = 25_000
SELECTOR_TIMEOUT_MS = 12_000
RENDER_SETTLE_MS = 2_000
RETRY_SETTLE_MS = 6_000
MAX_TEXT_CHARS = 15_000
# Anything shorter than this is a cookie banner + nav, not a posting.
SHELL_TEXT_CHARS = 400

# Where the posting text lives on the boards we know, so we can wait for it
# rather than for the whole SPA. Order matters only for readability.
KNOWN_SELECTORS = [
    ("myworkdayjobs.com", '[data-automation-id="jobPostingDescription"]'),
    ("greenhouse.io", "#content, .job__description, [class*='job-post']"),
    ("lever.co", ".section-wrapper .content, .posting"),
    ("ashbyhq.com", "[class*='_descriptionText'], [class*='description']"),
    ("icims.com", "#iCIMS_JobContent"),
    ("smartrecruiters.com", "#st-jobDescription, [class*='job-sections']"),
    ("workable.com", '[data-ui="job-description"]'),
    ("bamboohr.com", "#jobDescriptionText, .js-jobs-description"),
    ("jobvite.com", ".jv-job-detail-description"),
    ("rippling.com", "[class*='description']"),
]

SYSTEM_PROMPT = """You read the text of one job posting page and extract it faithfully.

If this looks like a real, current job posting, set found=true and fill in the fields from what's actually on the page. If it looks like an expired posting, a login wall, a generic listings index, or anything other than one specific job posting, set found=false and leave the rest null. Never invent details that aren't in the text."""


def _strip_html(html):
    text = re.sub(r"<(br|/p|/div|/li|/h\d|/tr)[^>]*>", "\n", html or "", flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def workday_json_url(url):
    """https://{tenant}.{wd}.myworkdayjobs.com[/{locale}]/{site}/job/{path}
    -> https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/job/{path}
    Returns None if the URL isn't a Workday posting."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host.endswith(".myworkdayjobs.com"):
        return None
    tenant = host.split(".")[0]
    segments = [s for s in parsed.path.split("/") if s]
    if "job" not in segments:
        return None
    job_at = segments.index("job")
    if job_at == 0 or job_at == len(segments) - 1:
        return None
    site = segments[job_at - 1]
    job_path = "/".join(segments[job_at + 1 :])
    return f"{parsed.scheme}://{host}/wday/cxs/{tenant}/{site}/job/{job_path}"


def _fetch_workday(url):
    """Returns posting text, or None to fall through to the browser."""
    api = workday_json_url(url)
    if not api:
        return None
    try:
        resp = requests.get(api, headers={"Accept": "application/json"}, timeout=20)
        resp.raise_for_status()
        info = (resp.json() or {}).get("jobPostingInfo") or {}
    except (requests.RequestException, ValueError) as exc:
        log.info("workday json fetch failed for %s: %s", api, exc)
        return None
    description = _strip_html(info.get("jobDescription") or "")
    if not description:
        return None
    header = [
        f"Title: {info.get('title')}" if info.get("title") else "",
        f"Location: {info.get('location')}" if info.get("location") else "",
        f"Posted: {info.get('startDate')}" if info.get("startDate") else "",
        f"Job ID: {info.get('jobReqId')}" if info.get("jobReqId") else "",
    ]
    return "\n".join(h for h in header if h) + "\n\n" + description


def _known_selector(url):
    host = (urlparse(url).hostname or "").lower()
    for needle, selector in KNOWN_SELECTORS:
        if host == needle or host.endswith("." + needle):
            return selector
    return None


def _fetch_browser(url):
    """Returns the page's visible text, or None if it couldn't be loaded."""
    from playwright.sync_api import sync_playwright

    selector = _known_selector(url)
    with sync_playwright() as p:
        chrome = browser.launch(p)
        try:
            page = chrome.new_page()
            try:
                page.goto(url, timeout=PAGE_LOAD_TIMEOUT_MS, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001 - Playwright's own TimeoutError/Error
                log.info("could not load %s: %s", url, exc)
                return None
            if selector:
                try:
                    page.wait_for_selector(selector, timeout=SELECTOR_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 - fall back to body text below
                    log.info("no known content selector appeared on %s; using body text", url)
            else:
                try:
                    page.wait_for_load_state("networkidle", timeout=SELECTOR_TIMEOUT_MS)
                except Exception:  # noqa: BLE001
                    pass
            page.wait_for_timeout(RENDER_SETTLE_MS)
            text = _body_text(page)
            if len(text) < SHELL_TEXT_CHARS:
                # Probably a client-rendered shell that hadn't painted yet.
                page.wait_for_timeout(RETRY_SETTLE_MS)
                text = _body_text(page)
        finally:
            chrome.close()
    text = (text or "").strip()
    return text[:MAX_TEXT_CHARS] if text else None


def _body_text(page):
    try:
        return page.inner_text("body") or ""
    except Exception as exc:  # noqa: BLE001
        log.info("could not read body text: %s", exc)
        return ""


def _fetch_text(url):
    text = _fetch_workday(url)
    if text:
        return text[:MAX_TEXT_CHARS]
    return _fetch_browser(url)


def fetch_opening(url):
    """Returns an OpeningDetails. Raises only on an LLM-call failure; an
    unreachable or unreadable page comes back as found=False, not an
    exception, since that's a normal outcome the worker already handles."""
    text = _fetch_text(url)
    if not text or len(text) < SHELL_TEXT_CHARS:
        return OpeningDetails(found=False)
    prompt = f"Job posting URL: {url}\n\nPage text:\n\n{text}"
    return llm.complete_json(SYSTEM_PROMPT, prompt, OpeningDetails, max_tokens=1200, temperature=0.1)
