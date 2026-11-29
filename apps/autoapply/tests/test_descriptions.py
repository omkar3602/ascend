"""#107 in AutoApply: Simplify's descriptions come through core/job_reader.py."""
import json
import time

import pytest

from app import create_app
from apps.autoapply.db import db
from apps.autoapply.models import Job
from apps.autoapply.scrapers import description_fetch, simplify
from core import job_feeds, job_reader
from tests.dbutil import fresh_url
from tests.test_job_reader import JOB, LEVER, MAIN, NOT_JOBS, PAGE

FORM = NOT_JOBS["a Lever application form"]


class FakeBrowser:
    def __init__(self, page=None):
        self.page, self.opened, self.closed = page, [], False

    def open(self, url):
        self.opened.append(url)
        if self.page is None:
            raise RuntimeError("no browser")
        return self.page

    def close(self):
        self.closed = True


def feed(monkeypatch, result):
    def fetch(url, html=""):
        if isinstance(result, Exception):
            raise result
        return job_feeds.Posting("Lever", text=result)
    monkeypatch.setattr(job_feeds, "fetch", fetch)


def test_no_browser_when_the_feed_answers(monkeypatch):
    feed(monkeypatch, JOB)
    browser = FakeBrowser()
    assert description_fetch.read(LEVER, browser).text == JOB and browser.opened == []


def test_the_page_when_it_does_not(monkeypatch):
    feed(monkeypatch, job_feeds.FeedError("answered 500"))
    browser = FakeBrowser(("https://jobs.lever.co/acme/12345678-aaaa", PAGE, MAIN, "Backend Engineer"))
    reading = description_fetch.read(LEVER, browser)
    assert browser.opened == ["https://jobs.lever.co/acme/12345678-aaaa"]          # the posting, not /apply
    assert reading.source == "page" and "2+ years" in reading.text


@pytest.mark.parametrize("why, page, reason", [
    ("not found: probably closed", ("https://jobs.lever.co/acme", PAGE, MAIN, ""), "goes somewhere else"),
    ("answered 500", ("https://jobs.lever.co/acme/12345678-aaaa", "", FORM, ""), "an application form"),
    ("answered 500", None, "didn't open"),
])
def test_nothing_rather_than_the_wrong_thing(monkeypatch, why, page, reason):
    feed(monkeypatch, job_feeds.FeedError(why))
    reading = description_fetch.read(LEVER, FakeBrowser(page))
    assert reading.text is None and reason in reading.why_not


def test_a_rate_limited_site_is_left_alone(monkeypatch):
    feed(monkeypatch, job_feeds.FeedError("rate limited"))
    browser = FakeBrowser(("x", PAGE, MAIN, ""))
    assert description_fetch.read(LEVER, browser).text is None and browser.opened == []


def test_one_bad_posting_never_stops_a_sync(monkeypatch):
    browser = FakeBrowser()
    monkeypatch.setattr(description_fetch, "Browser", lambda: browser)
    monkeypatch.setattr(job_reader, "from_feed", lambda url: 1 / 0)
    with description_fetch.browser_session() as fetch:
        assert fetch(LEVER) is None and fetch("") is None
    assert browser.closed


@pytest.mark.parametrize("why, asked", [("not found: probably closed", 3), ("rate limited", 6)])
def test_a_posting_that_gives_nothing_is_not_asked_for_all_day(monkeypatch, why, asked):
    """Three tries; not counting the ones a rate limited site never got."""
    calls = []
    monkeypatch.setattr(description_fetch, "_tries", description_fetch.collections.Counter())
    monkeypatch.setattr(description_fetch, "Browser", FakeBrowser)
    monkeypatch.setattr(description_fetch, "read", lambda url, browser: calls.append(url) or job_reader.Reading(tried=[f"feed: {why}"]))
    for _ in range(6):                                                             # six hourly syncs
        with description_fetch.browser_session() as fetch:
            assert fetch(LEVER) is None
    assert len(calls) == asked


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path), "TESTING": True}, background=False, apps=["autoapply"])
    simplify._reread.clear()
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


def sync(app, monkeypatch, read, *listed):
    """A Simplify sync whose list has `listed` (ids) and whose reader is `read`."""
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps([{"id": n, "title": "Software Engineer", "url": f"https://jobs.lever.co/acme/{n}/apply", "company_name": "Acme",
                                "active": True, "is_visible": True, "date_posted": int(time.time()) - 3600} for n in listed]).encode()
    asked = []

    class Session:
        def __enter__(self):
            return lambda url: asked.append(url) or read

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(simplify.urllib.request, "urlopen", lambda *a, **kw: Response())
    monkeypatch.setattr(description_fetch, "browser_session", lambda: Session())
    result = simplify.sync_jobs(app)
    return asked, result


def job(n, status="new", description=FORM):
    row = Job(source="simplify", external_id=n, title="Software Engineer", company="Acme", job_url=f"https://jobs.lever.co/acme/{n}/apply",
              status=status, description=description)
    db.session.add(row)
    db.session.commit()
    return row.id


def text_of(job_id):
    return db.session.get(Job, job_id).description


def test_a_good_description_is_kept_and_a_form_is_read_again(app, monkeypatch):
    good, bad = job("good", description=JOB), job("bad")
    asked, _ = sync(app, monkeypatch, "new " + JOB, "good", "bad")
    assert asked == ["https://jobs.lever.co/acme/bad/apply"]
    assert text_of(good) == JOB and text_of(bad) == "new " + JOB
    assert db.session.get(Job, bad).job_url.endswith("/apply")                     # the link it applies through doesn't change


def test_waiting_postings_off_the_list_are_read_again_once_and_decided_ones_never(app, monkeypatch):
    waiting, applied, passed, good = job("w"), job("a", "applied"), job("p", "passed"), job("g", description=JOB)
    asked, result = sync(app, monkeypatch, JOB)
    assert asked == ["https://jobs.lever.co/acme/w/apply"] and result["reread"] == 1
    assert text_of(waiting) == JOB and text_of(good) == JOB
    assert text_of(applied) == FORM and text_of(passed) == FORM


def test_a_form_that_cannot_be_read_again_becomes_no_description(app, monkeypatch):
    waiting = job("w")
    assert sync(app, monkeypatch, None)[1]["reread"] == 1
    assert text_of(waiting) is None
    assert sync(app, monkeypatch, JOB)[0] == []                                    # once


def test_a_feeds_short_text_is_not_read_every_hour(app, monkeypatch):
    odd = job("odd")
    sync(app, monkeypatch, "Un poste en français. " * 20, "odd")                   # real, though it doesn't look like a job here
    assert sync(app, monkeypatch, JOB, "odd")[0] == [] and text_of(odd).startswith("Un poste")

