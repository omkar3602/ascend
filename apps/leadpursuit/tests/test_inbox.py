"""The leads inbox (Phase 4b). Done when: a day's Duet file appears in the
Discover queue within an hour of Duet finishing, with no download or upload by
you. Here GitHub is a fake: the worker's daily check lists leads/, imports
each new file into Discover (never onto the board), and records it so nothing
imports twice."""
import json
import os
from datetime import date, datetime, timedelta

import pytest

from apps.leadpursuit import config
from apps.leadpursuit.models import Candidate, Company, Contact, InboxFile
from apps.leadpursuit.services import inbox
from core import github_inbox
from core.daily import DailyJob

DAY_ROWS = [
    {"Company": "Versana", "Opening title": "DevOps Engineer", "Opening link": "https://jobs.lever.co/versana/1",
     "Recruiter name": "David Kamp", "Recruiter title": "CTO", "Recruiter email": "dkamp@versana.io",
     "Recruiter LinkedIn": "https://www.linkedin.com/in/davidkamp"},
    {"Company": "Cova", "Opening title": "Founding Growth Engineer", "Opening link": "",
     "Recruiter name": "Jordan Ibe", "Recruiter title": "Founder", "Recruiter email": "",
     "Recruiter LinkedIn": "https://www.linkedin.com/in/jordanibe"},
]


class FakeGitHub:
    """api.github.com for one repo: a folder listing and blobs by sha."""

    def __init__(self):
        self.files = {}          # name -> (sha, bytes)
        self.status = 200
        self.calls = []

    def put(self, name, content, sha=None):
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.files[name] = (sha or f"sha-{name}-{len(self.files)}", data)

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        assert headers["Authorization"] == "Bearer test-token" and timeout
        if self.status != 200:
            return Response(self.status, b"{}")
        if url.endswith(f"/contents/{config.LEADS_INBOX_DIR}"):
            if not self.files:
                return Response(404, b"{}")
            d = config.LEADS_INBOX_DIR
            listing = [{"type": "file", "name": n, "path": f"{d}/{n}", "sha": sha} for n, (sha, _) in self.files.items()]
            return Response(200, json.dumps(listing + [{"type": "dir", "name": "old", "path": f"{d}/old", "sha": "d"}]).encode())
        sha = url.rsplit("/", 1)[-1]
        assert headers["Accept"] == "application/vnd.github.raw"
        for blob_sha, data in self.files.values():
            if blob_sha == sha:
                return Response(200, data)
        return Response(404, b"{}")


class Response:
    def __init__(self, status_code, content):
        self.status_code, self.content = status_code, content

    def json(self):
        return json.loads(self.content)


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setenv("LEADS_INBOX_REPO", "omkar/ascend-inbox")       # read by core/github_inbox.py (#81)
    monkeypatch.setenv("LEADS_INBOX_TOKEN", "test-token")
    assert config.LEADS_INBOX_DIR == "leads"   # #81: the folder is leads/ (was inbox/)
    monkeypatch.setattr(github_inbox.requests, "get", fake.get)
    return fake


@pytest.fixture
def pushes(monkeypatch):
    from core import push
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append((title, body, url)))
    return sent


def downloads(github):
    return [url for url, _ in github.calls if "/git/blobs/" in url]


def test_a_days_file_lands_in_discover_not_on_the_board(app, client, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS)
    (record,) = inbox.check()
    assert record.day == date(2026, 11, 27) and record.rows_added == 2 and record.error is None
    rows = Candidate.query.order_by(Candidate.id).all()
    assert [(c.company, c.day) for c in rows] == [("Versana", date(2026, 11, 27)), ("Cova", date(2026, 11, 27))]
    versana = rows[0]   # all 7 columns, LinkedIn links included
    assert (versana.opening_title, versana.opening_url, versana.name, versana.person_title, versana.email,
            versana.linkedin_url) == ("DevOps Engineer", "https://jobs.lever.co/versana/1", "David Kamp", "CTO",
                                      "dkamp@versana.io", "https://www.linkedin.com/in/davidkamp")
    assert Company.query.count() == 0 and Contact.query.count() == 0   # nothing on the board until you Keep
    assert pushes == []   # #79: new leads are in the 10 AM summary, not a push of their own
    page = client.get("/leadpursuit/discover?day=2026-11-27").get_data(as_text=True)
    assert "Versana" in page and "Cova" in page and "omkar/ascend-inbox" in page and "2 new rows from 1 file(s)" in page


def test_nothing_imports_twice(app, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS)
    inbox.check()
    assert inbox.check() == [] and inbox.check() == []
    assert len(downloads(github)) == 1 and Candidate.query.count() == 2 and InboxFile.query.count() == 1
    assert pushes == [] and inbox.status()["message"] == "No new files"


def test_a_file_duet_rewrites_adds_only_its_new_rows(app, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS[:1], sha="first")
    inbox.check()
    github.put("2026-11-27.json", DAY_ROWS, sha="second")   # Duet saved the day again, with one more lead
    (record,) = inbox.check()
    assert record.rows_added == 1 and Candidate.query.count() == 2 and InboxFile.query.count() == 2


def test_several_days_import_oldest_first_each_under_its_own_day(app, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS[1:])
    github.put("2026-11-26.json", {"rows": DAY_ROWS[:1]})   # the {"rows": [...]} shape works too
    records = inbox.check()
    assert [r.day for r in records] == [date(2026, 11, 26), date(2026, 11, 27)]
    assert {(c.company, c.day) for c in Candidate.query} == {("Versana", date(2026, 11, 26)), ("Cova", date(2026, 11, 27))}


def test_a_file_it_cant_read_is_recorded_once_and_you_hear_about_it(app, client, github, pushes):
    github.put("2026-11-27.json", b"{not json")
    github.put("leads.json", DAY_ROWS)      # no day in the name
    github.put("README.md", b"# ignored")   # not a leads file
    records = inbox.check()
    assert sorted((r.path, bool(r.error)) for r in records) == [("leads/2026-11-27.json", True), ("leads/leads.json", True)]
    assert "Not valid JSON" in next(r.error for r in records if r.path.endswith("27.json"))
    assert "YYYY-MM-DD" in next(r.error for r in records if r.path.endswith("leads.json"))
    assert Candidate.query.count() == 0 and inbox.check() == []          # not retried every day
    assert len(pushes) == 1 and "Couldn't read" in pushes[0][1]          # one push, not one a day
    assert inbox.status()["ok"] is False and "leads/2026-11-27.json" in inbox.status()["message"]   # still said
    page = client.get("/leadpursuit/discover").get_data(as_text=True)
    assert "dv-inbox-bad" in page and "checked every weekday at 9:55 AM" in page   # #41, #79, #109
    github.put("2026-11-27.json", DAY_ROWS, sha="fixed")                 # fixed in the repo: a new sha
    github.files.pop("leads.json")
    (record,) = inbox.check()
    assert record.rows_added == 2 and inbox.status()["ok"] is True


def test_rows_the_import_cant_use_are_counted_not_added(app, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS + [{"Company": "", "Recruiter name": "Nobody"},
                                              {"Company": "Initech", "Recruiter email": "not-an-email"}])
    (record,) = inbox.check()
    assert record.rows_added == 2 and record.rows_skipped == 2


def test_an_xlsx_in_the_inbox_works_like_import(app, github, pushes):
    import io

    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(list(DAY_ROWS[0]))
    wb.active.append(list(DAY_ROWS[0].values()))
    buf = io.BytesIO()
    wb.save(buf)
    github.put("2026-11-27.xlsx", buf.getvalue())
    (record,) = inbox.check()
    assert record.rows_added == 1 and Candidate.query.one().company == "Versana"


def test_a_refused_token_records_nothing_and_says_why(app, client, github, pushes):
    github.put("2026-11-27.json", DAY_ROWS)
    github.status = 401
    assert inbox.check() == []
    assert InboxFile.query.count() == 0 and Candidate.query.count() == 0 and pushes == []
    assert "refused the token" in inbox.status()["message"]
    github.status = 200   # fixed: the next check picks the file up
    assert len(inbox.check()) == 1


def test_no_inbox_folder_yet_is_not_an_error(app, github, pushes):
    assert inbox.check() == [] and inbox.status()["ok"] is True


def test_off_until_the_repo_and_token_are_set(app, client, monkeypatch, github):
    monkeypatch.delenv("LEADS_INBOX_TOKEN")
    assert not inbox.configured() and inbox.check() == [] and github.calls == []
    assert "dv-inbox" not in client.get("/leadpursuit/discover").get_data(as_text=True)


def test_the_inbox_is_read_once_a_day_after_duet(tmp_path, monkeypatch):
    """#41, #79: once a day at 9:55 AM New York time (Duet runs at 9, the summary goes at 10), late after a sleeping Mac, never twice a day."""
    from zoneinfo import ZoneInfo
    monkeypatch.delenv("LEADS_INBOX_AT", raising=False)
    assert github_inbox.check_time() == (9, 55) and github_inbox.check_time_label() == "9:55 AM"   # one setting for both inboxes (#81)
    for value, expected in (("10:30", (10, 30)), ("25:00", (9, 55)), ("soon", (9, 55))):
        monkeypatch.setenv("LEADS_INBOX_AT", value)
        assert github_inbox.check_time() == expected

    ny = ZoneInfo("America/New_York")
    ran = []
    job = DailyJob("leads inbox", hour=10, minute=0, tz=ny, state_file=str(tmp_path / "daily.json"), job=lambda: ran.append(1))

    class App:
        class logger:
            exception = staticmethod(lambda *a: None)

    assert not job.tick(App, datetime(2026, 11, 28, 9, 59, tzinfo=ny))   # before 10: Duet may still be writing
    assert job.tick(App, datetime(2026, 11, 28, 10, 0, tzinfo=ny))
    assert not job.tick(App, datetime(2026, 11, 28, 15, 0, tzinfo=ny))   # once a day
    assert job.tick(App, datetime(2026, 11, 29, 13, 5, tzinfo=ny))       # the Mac slept through 10: runs on waking
    assert len(ran) == 2




def test_files_moved_from_inbox_to_leads_are_not_read_again(app, client, github, pushes):
    """#81: the folder was renamed inbox/ -> leads/. A file is known by its name and sha, so the
    days already imported (and their dismissed leads, deleted at midnight) don't come back."""
    from core.db import db
    github.put("2026-11-27.json", DAY_ROWS, sha="same")
    db.session.add(InboxFile(path="inbox/2026-11-27.json", sha="same", day=date(2026, 11, 27), rows_added=2))
    db.session.commit()
    assert inbox.check() == [] and Candidate.query.count() == 0 and downloads(github) == []
    github.put("2026-11-27.json", DAY_ROWS[:1], sha="rewritten")              # Duet rewrote it: read again
    assert [r.path for r in inbox.check()] == ["leads/2026-11-27.json"]


def test_the_rows_shape_with_short_keys(app, client, github, pushes):
    """#81: the leads file in DreamList's shape: {"rows": [...]} with short lowercase keys, {"rows": []} on an empty day."""
    rows = [{"company": "Versana", "opening_title": "DevOps Engineer", "opening_link": "https://jobs.lever.co/versana/1",
             "recruiter_name": "David Kamp", "recruiter_title": "CTO", "recruiter_email": "dkamp@versana.io",
             "recruiter_linkedin": "https://www.linkedin.com/in/davidkamp"}]
    github.put("2026-11-28.json", {"rows": rows})
    github.put("2026-11-29.json", {"rows": []})
    records = inbox.check()
    assert [(r.path, r.rows_added, r.error) for r in records] == [("leads/2026-11-28.json", 1, None), ("leads/2026-11-29.json", 0, None)]
    c = Candidate.query.one()
    assert (c.company, c.opening_title, c.name, c.person_title, c.email, c.linkedin_url) == (
        "Versana", "DevOps Engineer", "David Kamp", "CTO", "dkamp@versana.io", "https://www.linkedin.com/in/davidkamp")


def test_two_checks_at_once_import_the_file_once_and_neither_fails(app, github, pushes, monkeypatch):
    """#171: the 9:55 job and the 10 AM summary fire together after the Mac sleeps."""
    import threading
    import time
    github.put("2026-11-27.json", DAY_ROWS)
    slow_get = github.get

    def get(url, headers=None, timeout=None):
        time.sleep(0.2)   # holds the first check open while the second starts
        return slow_get(url, headers=headers, timeout=timeout)
    monkeypatch.setattr(github_inbox.requests, "get", get)
    results, errors = [], []

    def run():
        with app.app_context():
            try:
                results.append(len(inbox.check()))
            except Exception as exc:   # pragma: no cover - the bug this guards against
                errors.append(exc)
    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == [] and sorted(results) == [0, 1]
    assert len(downloads(github)) == 1 and Candidate.query.count() == 2 and InboxFile.query.count() == 1
    assert inbox.status()["ok"] and inbox.status()["message"] == "2 new rows from 1 file(s)"   # the second didn't overwrite it
    assert not [n for n in os.listdir(config.INSTANCE_DIR) if n.endswith(".tmp")]
