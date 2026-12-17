"""Red 1b (#40), done when: a day's Duet openings appear in Discover (#112; under To apply before) with no download or
upload by you, with no duplicates."""
import json
import pathlib

import pytest

from app import create_app
from apps.dreamlist import discover, imports, inbox
from core import github_inbox, push
from core.db import db
from apps.dreamlist.models import DiscoveredOpening
from core.models import Application
from tests.dbutil import fresh_url

DAY = {"rows": [
    {"company": "Databricks", "role": "Software Engineer, Web Products", "location": "Mountain View, CA",
     "link": "https://www.databricks.com/company/careers/x/1", "date_posted": ""},
    {"company": "Meta", "role": "Data Engineer", "location": "Chicago, IL",
     "link": "https://www.metacareers.com/profile/job_details/2/", "date_posted": "2026-11-27"},
    {"company": "Stripe", "role": "Software Engineer", "location": "New York, NY",          # not a target
     "link": "https://stripe.com/jobs/3", "date_posted": ""},
]}


class FakeRepo:
    def __init__(self):
        self.files, self.blobs = {}, {}

    def put(self, name, doc, sha):
        data = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        self.files[f"openings/{name}"] = sha
        self.blobs[sha] = data

    def list_files(self, folder, suffixes=(".json",)):
        assert folder == "openings"
        return [{"path": p, "name": p.split("/")[-1], "sha": s} for p, s in self.files.items()]

    def download(self, sha):
        return self.blobs[sha]


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    app.instance_path = str(tmp_path / "instance")
    with app.app_context():
        db.create_all()
        for name in ("Databricks", "Meta"):
            imports.add_target(name, "", "")
        db.session.commit()
        yield app
        db.session.remove()


@pytest.fixture
def repo(monkeypatch):
    fake = FakeRepo()
    monkeypatch.setenv("LEADS_INBOX_REPO", "omkar/ascend-inbox")
    monkeypatch.setenv("LEADS_INBOX_TOKEN", "token")
    monkeypatch.setattr(github_inbox, "list_files", fake.list_files)
    monkeypatch.setattr(github_inbox, "download", fake.download)
    return fake


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append((title, body, url)))
    return sent


def saved():
    assert Application.query.count() == 0                                           # nothing in Applications until Keep
    return sorted((o.company, o.role) for o in DiscoveredOpening.query)


def test_a_days_openings_land_in_discover_once(app, repo, pushes):
    repo.put("2026-11-28.json", DAY, sha="a1")
    inbox.check()
    assert saved() == [("Databricks", "Software Engineer, Web Products"), ("Meta", "Data Engineer")]   # Stripe isn't a target
    assert pushes == []   # #79: new openings are in the 10 AM summary, not a push of their own
    assert inbox.status()["ok"] and inbox.status()["message"] == "2 new openings from 1 file(s)"

    assert inbox.check() == [] and len(saved()) == 2                               # the same file: read once
    more = {"rows": DAY["rows"] + [{"company": "Meta", "role": "Software Engineer", "location": "Bellevue, WA",
                                    "link": "https://www.metacareers.com/profile/job_details/4/", "date_posted": ""}]}
    repo.put("2026-11-28.json", more, sha="a2")                                       # Duet rewrote it
    repo.put("2026-11-29.json", DAY, sha="b1")                                        # the next day lists them again
    inbox.check()
    assert len(saved()) == 3 and pushes == []                                       # no duplicates
    assert [str(d) for d, _, _ in discover.days()] == ["2026-11-28"]                # the file's day; nothing new on the 29th
    client = app.test_client()
    assert "Duet's openings come in by themselves" in client.get("/dreamlist/discover").get_data(as_text=True)
    assert "Duet's openings" not in client.get("/dreamlist/").get_data(as_text=True)


def test_a_broken_file_is_flagged_until_fixed(app, repo, pushes):
    repo.put("2026-11-28.json", b"{not json", sha="bad")
    inbox.check()
    assert saved() == [] and pushes == [("DreamList", "Couldn't read 2026-11-28.json.", "/dreamlist/discover")]
    assert not inbox.status()["ok"] and "openings/2026-11-28.json" in inbox.status()["message"]
    inbox.check()
    assert len(pushes) == 1 and not inbox.status()["ok"]                             # one push, still flagged
    assert "dv-inbox-bad" in app.test_client().get("/dreamlist/discover").get_data(as_text=True)
    repo.put("2026-11-28.json", DAY, sha="fixed")
    inbox.check()
    assert inbox.status()["ok"] and len(saved()) == 2
    repo.put("2026-11-30.json", {"rows": "nope"}, sha="shape")
    inbox.check()
    assert "Expected" in json.loads(pathlib.Path(app.instance_path, "openings_inbox.json").read_text())["files"]["openings/2026-11-30.json"]["error"]


def test_off_without_a_repo_and_token(app, monkeypatch):
    monkeypatch.delenv("LEADS_INBOX_TOKEN", raising=False)
    assert inbox.check() == []
    assert "dv-inbox" not in app.test_client().get("/dreamlist/discover").get_data(as_text=True)


def test_the_worker_reads_it_each_weekday_at_9_55(tmp_path, monkeypatch):
    from apps.autoapply import web as autoapply_web
    from apps.tailorkit.services import jobs as tailor_jobs
    from core.daily import DailyJob
    started, weekdays = [], {}
    # No real background work in a test: stub every starter, as tests/test_worker.py does.
    for name in ("start_apply_worker", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app, name=name: started.append(name))
    monkeypatch.setattr(tailor_jobs, "start_runners", lambda app: started.append("tailoring runners"))
    monkeypatch.setattr(DailyJob, "start", lambda self, app: started.append((self.name, self.hour, self.minute)) or weekdays.update({self.name: self.weekdays_only}))
    monkeypatch.setenv("LEADS_INBOX_REPO", "omkar/ascend-inbox")
    monkeypatch.setenv("LEADS_INBOX_TOKEN", "token")
    url = {"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}
    create_app(url)
    assert ("openings inbox", 9, 55) not in started                                    # never the website
    create_app(url, background=True)
    assert weekdays == {"leads inbox": True, "openings inbox": True, "daily summary": True, "dismissed cleanup": False}   # #109
    assert ("openings inbox", 9, 55) in started
    monkeypatch.setenv("LEADS_INBOX_AT", "10:30")
    assert github_inbox.check_time() == (10, 30)
    monkeypatch.setenv("LEADS_INBOX_AT", "soon")
    assert github_inbox.check_time() == (9, 55)



def test_openings_with_sheet_style_headers_read_too(app, repo, pushes):
    """#81: both inbox readers take either header style."""
    repo.put("2026-11-30.json", {"rows": [{"Company": "Meta", "Role": "Data Engineer", "Location": "Chicago, IL",
                                           "Link": "https://www.metacareers.com/profile/job_details/9/", "Date posted": "2026-11-29"}]}, sha="c1")
    inbox.check()
    assert saved() == [("Meta", "Data Engineer")]


def test_two_checks_at_once_import_the_file_once_and_neither_fails(app, repo, pushes, monkeypatch):
    """#171: on Dec 16 a second check inserted the same openings, failed, said "The check failed"
    and saved a stale state without the file it had just read."""
    import threading
    import time
    repo.put("2026-11-28.json", DAY, sha="a1")
    fast = repo.download

    def download(sha):
        time.sleep(0.3)   # holds the first check open while the second starts
        return fast(sha)
    monkeypatch.setattr(github_inbox, "download", download)
    results, errors = [], []

    def run():
        with app.app_context():
            try:
                results.append(len(inbox.check()))
            except Exception as exc:   # pragma: no cover - the bug this guards against
                errors.append(exc)
            finally:
                db.session.remove()
    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == [] and sorted(results) == [0, 1]
    assert len(saved()) == 2
    assert inbox.status()["ok"] and inbox.status()["message"] == "2 new openings from 1 file(s)"
    state = json.loads((pathlib.Path(app.instance_path) / "openings_inbox.json").read_text())
    assert state["files"]["openings/2026-11-28.json"]["sha"] == "a1"   # the file is listed as read
    assert inbox.check() == []                                           # so the next check skips it
    assert not list(pathlib.Path(app.instance_path).glob("*.tmp"))


def test_each_save_keeps_what_another_writer_saved(app, repo, pushes):
    """#171: the state is read afresh before each save, so a file recorded meanwhile stays."""
    repo.put("2026-11-28.json", DAY, sha="a1")
    original = inbox._load
    calls = []

    def load():
        state = original()
        if not calls:   # the check's first read; then another writer records a file
            pathlib.Path(app.instance_path).mkdir(parents=True, exist_ok=True)
            (pathlib.Path(app.instance_path) / "openings_inbox.json").write_text(
                json.dumps({"files": {"openings/other.json": {"sha": "z9"}}}))
        calls.append(1)
        return state
    inbox._load = load
    try:
        inbox.check()
    finally:
        inbox._load = original
    files = json.loads((pathlib.Path(app.instance_path) / "openings_inbox.json").read_text())["files"]
    assert set(files) == {"openings/other.json", "openings/2026-11-28.json"}
