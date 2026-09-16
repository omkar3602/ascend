"""Read one job posting URL into the fields the tailor and drafter need.

Used for openings that arrive as bare links (spreadsheet imports). There is
no server-side fetch tool on OpenRouter's chat-completions API, so this
fetches the page itself with headless Chrome (same approach auto-apply uses
for job-description scraping) and hands the extracted text to the model to
turn into a strict OpeningDetails object.
"""
import logging

from services import browser, llm
from services.llm_schema import OpeningDetails

log = logging.getLogger(__name__)

PAGE_LOAD_TIMEOUT_MS = 20_000
RENDER_SETTLE_MS = 1500
MAX_TEXT_CHARS = 15_000

SYSTEM_PROMPT = """You read the text of one job posting page and extract it faithfully.

If this looks like a real, current job posting, set found=true and fill in the fields from what's actually on the page. If it looks like an expired posting, a login wall, a generic listings index, or anything other than one specific job posting, set found=false and leave the rest null. Never invent details that aren't in the text."""


def _fetch_text(url):
    """Returns the page's visible text, or None if it couldn't be loaded."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        chrome = browser.launch(p)
        try:
            page = chrome.new_page()
            try:
                page.goto(url, timeout=PAGE_LOAD_TIMEOUT_MS, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001 - Playwright's own TimeoutError/Error
                log.info("could not load %s: %s", url, exc)
                return None
            page.wait_for_timeout(RENDER_SETTLE_MS)  # let client-rendered ATS boards paint
            try:
                text = page.inner_text("body")
            except Exception as exc:  # noqa: BLE001
                log.info("could not read body text from %s: %s", url, exc)
                return None
        finally:
            chrome.close()
    text = (text or "").strip()
    return text[:MAX_TEXT_CHARS] if text else None


def fetch_opening(url):
    """Returns an OpeningDetails. Raises only on an LLM-call failure; an
    unreachable or unreadable page comes back as found=False, not an
    exception, since that's a normal outcome the worker already handles."""
    text = _fetch_text(url)
    if text is None:
        return OpeningDetails(found=False)
    prompt = f"Job posting URL: {url}\n\nPage text:\n\n{text}"
    return llm.complete_json(SYSTEM_PROMPT, prompt, OpeningDetails, max_tokens=1200, temperature=0.1)
