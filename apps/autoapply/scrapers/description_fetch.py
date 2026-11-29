"""A posting's description, for sources whose lists don't have one (Simplify).

core/job_reader.py decides what the description is (#107): the job site's
official feed, else the posting's page, else nothing. This adds the browser
for that page: one headless Chrome per sync, opened only when a feed doesn't
answer. Public postings behind no login, so unlike automation/browser.py it
never needs the headed-login fallback.

Never raises: a posting that can't be read has no description, with the reason
in the log, and the sync goes on.
"""
import collections
import contextlib
import logging

from playwright.sync_api import sync_playwright

from core import job_reader

log = logging.getLogger(__name__)

PAGE_LOAD_TIMEOUT_MS = 15_000
RENDER_SETTLE_MS = 1500          # client-rendered pages need a beat to paint
RENDER_WAIT_MS = 6_000           # ... and some (Workday, Oracle) longer: wait for this much text, up to this long
RENDERED_CHARS = 1200
MAX_TRIES = 3                    # for a posting that gives nothing: the hourly sync would ask all day
_tries = collections.Counter()   # link -> times it gave nothing, while the process runs

_STEALTH_ARGS = ["--disable-blink-features=AutomationControlled"]
_STEALTH_INIT_SCRIPT = "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
_MAIN = "() => (document.querySelector('main') || document.querySelector('[role=main]') || document.querySelector('article') || document.body).innerText"
_TITLE = """() => ((document.querySelector('meta[property="og:title"]') || {}).content || '')"""


class Browser:
    """One headless Chrome, started the first time a page is needed."""

    def __init__(self):
        self._playwright = self._browser = self._context = None
        self._failed = False

    def open(self, url):
        """(final address, HTML, main text, og:title) of a page."""
        page = self._start().new_page()
        try:
            page.goto(url, timeout=PAGE_LOAD_TIMEOUT_MS, wait_until="domcontentloaded")
            page.wait_for_timeout(RENDER_SETTLE_MS)
            with contextlib.suppress(Exception):      # a short page: take what's there
                page.wait_for_function(f"document.body.innerText.length > {RENDERED_CHARS}", timeout=RENDER_WAIT_MS)
            return page.url, page.content(), page.evaluate(_MAIN), page.evaluate(_TITLE)
        finally:
            page.close()

    def _start(self):
        if self._failed:
            raise RuntimeError("no browser")
        if self._context is None:
            try:
                self._playwright = sync_playwright().start()
                self._browser = self._playwright.chromium.launch(headless=True, channel="chrome", args=_STEALTH_ARGS)
                self._context = self._browser.new_context()
                self._context.add_init_script(_STEALTH_INIT_SCRIPT)
            except Exception:
                self._failed = True      # no Chrome here: feeds still work
                self.close()
                raise
        return self._context

    def close(self):
        for thing, method in ((self._context, "close"), (self._browser, "close"), (self._playwright, "stop")):
            if thing is not None:
                with contextlib.suppress(Exception):
                    getattr(thing, method)()
        self._playwright = self._browser = self._context = None


def read(url, browser):
    """The Reading (core/job_reader.py) for a posting's link."""
    reading = job_reader.from_feed(url)
    if reading.text or any("rate limited" in why for why in reading.tried):   # its page wouldn't load either: next sync
        return reading
    try:
        final, html, main_text, title = browser.open(job_reader.page_url(url))
    except Exception as exc:  # noqa: BLE001 - a page that won't open is a posting with no description
        reading.tried.append(f"page: didn't open ({type(exc).__name__})")
        return reading
    if job_reader.moved_on(url, final):
        reading.tried.append("page: the link goes somewhere else now")
        return reading
    return job_reader.from_page(final, html, main_text, title, reading)


@contextlib.contextmanager
def browser_session():
    """Yields `fetch(url) -> str | None`, sharing one browser for the `with` block."""
    browser = Browser()

    def fetch(url):
        if not url or _tries[url] >= MAX_TRIES:
            return None
        try:
            reading = read(url, browser)
        except Exception:  # noqa: BLE001 - never fail the sync over one posting
            log.exception("[description] %s failed", url)
            _tries[url] += 1
            return None
        if reading.text:
            log.info("[description] %s: %s characters from the %s", url, len(reading.text), reading.source)
        else:
            if not any("rate limited" in why for why in reading.tried):
                _tries[url] += 1
            log.info("[description] %s: none (%s)", url, reading.why_not)
        return reading.text

    try:
        yield fetch
    finally:
        browser.close()
