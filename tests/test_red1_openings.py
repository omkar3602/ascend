"""DreamList's target list and openings import (build plan red 1). Done when:
a day's .xlsx puts its target-company openings in Discover (#112; under Saved before), with no
duplicates on re-import, and the next auto-apply run logs those companies as
skipped."""
import io
from datetime import datetime, timedelta

import pytest
from openpyxl import Workbook

from app import create_app
from apps.autoapply.automation import auto_apply_run, filters
from apps.dreamlist import discover
from apps.dreamlist.models import DiscoveredOpening
from core import companies
from core.db import db
from core.models import Application, Company, JobPosting
from tests.dbutil import fresh_url


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
    filters.set_target_companies(())


@pytest.fixture
def client(app):
    return app.test_client()


def xlsx(rows, extra_sheet=None):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    if extra_sheet:
        other = wb.create_sheet("older")
        for row in extra_sheet:
            other.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def upload(client, url, rows, name="file.xlsx", **kw):
    return client.post(url, data={"file": (xlsx(rows, **kw), name), "day": "2026-11-27"}, content_type="multipart/form-data",
                       follow_redirects=True)


IMPORT = "/dreamlist/discover/import"


def decide(client, action, **data):
    return client.post("/dreamlist/discover/decide", data={"day": "2026-11-27", "action": action, **data},
                       follow_redirects=True).get_data(as_text=True)


def in_discover(**by):
    return DiscoveredOpening.query.filter_by(**by).order_by(DiscoveredOpening.id).all()


TARGETS = [["company", "careers_url", "notes"],
           ["Google", "https://careers.google.com", "dream"],
           ["Stripe, Inc.", "stripe.com/jobs", ""],
           ["Microsoft", "https://jobs.careers.microsoft.com", ""]]

OPENINGS = [["company", "role", "location", "link", "date posted"],
            ["Google", "Software Engineer III", "New York, NY", "https://careers.google.com/jobs/1", datetime(2026, 11, 26)],
            ["Stripe", "Software Engineer, Payments", "Seattle, WA", "https://stripe.com/jobs/2", "2026-11-25"],
            ["Google", "Senior Staff Software Engineer", "Mountain View, CA", "https://careers.google.com/jobs/3", None],
            ["Microsoft", "Software Engineer", "London, UK", "https://jobs.careers.microsoft.com/4", None],
            ["Figma", "Software Engineer", "New York, NY", "https://figma.com/5", None]]


def test_the_target_list_uploads_and_updates_without_duplicates(client):
    page = upload(client, "/dreamlist/targets", TARGETS).get_data(as_text=True)
    assert "3 added" in page
    google = companies.find("Google")
    assert google.is_target and google.careers_url == "https://careers.google.com" and google.target_notes == "dream"
    assert companies.find("Stripe").careers_url == "https://stripe.com/jobs"
    page = upload(client, "/dreamlist/targets", [TARGETS[0], ["Google", "https://careers.google.com/new", ""]]).get_data(as_text=True)
    assert "0 added · 1 updated" in page
    assert Company.query.filter_by(is_target=True).count() == 3 and companies.find("Google").careers_url.endswith("/new")


def test_targets_by_hand_and_removed(client):
    client.post("/dreamlist/targets", data={"company": "Anthropic", "careers_url": "anthropic.com/careers"})
    company = companies.find("Anthropic")
    assert company.is_target and company.careers_url == "https://anthropic.com/careers"
    assert "Greenhouse" not in client.get("/dreamlist/targets").get_data(as_text=True)
    client.post(f"/dreamlist/targets/{company.id}/remove")
    assert not companies.find("Anthropic").is_target


def test_a_days_file_waits_in_discover_and_keep_puts_it_under_to_apply(client):
    upload(client, "/dreamlist/targets", TARGETS)
    page = upload(client, IMPORT, OPENINGS, extra_sheet=[["company", "role"], ["Google", "Old role"]]).get_data(as_text=True)
    assert "2 new openings for Fri, Nov 27 from file.xlsx" in page and "Skipped 3 rows" in page
    assert "not on your target list" in page and "Staff" in page and "location outside the US and Canada" in page
    assert "Fri, Nov 27 · 2 openings" in page and "2 to review" in page and "Old role" not in page   # only the first sheet is read
    assert Application.query.count() == 0 and JobPosting.query.count() == 0                # nothing until Keep
    page = upload(client, IMPORT, OPENINGS).get_data(as_text=True)                          # the same file again
    assert "0 new openings · 2 already there" in page and len(in_discover()) == 2

    google, stripe = in_discover()
    page = decide(client, f"keep:{google.id}")
    assert "Kept 1 opening: it is in Applications under To apply." in page and "Open application" in page
    card = Application.query.one()
    assert card.channel == "manual" and card.status == "saved" and google.application_id == card.id
    assert card.posting.title == "Software Engineer III" and card.posting.location == "New York, NY"
    assert card.posting.posted_at == datetime(2026, 11, 26) and card.posting.company_id == companies.find("Google").id
    decide(client, "keep-selected", ids=[google.id, stripe.id])                             # kept ones aren't kept twice
    assert Application.query.count() == 2 and discover.pending_count() == 0
    board = client.get("/dreamlist/").get_data(as_text=True)
    assert '<span class="kanban-count">2</span>' in board and "Target companies · 3" in board
    assert "AutoApply skips every company" in client.get("/dreamlist/targets").get_data(as_text=True)


def test_dismiss_restore_and_the_midnight_cutoff(client):
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, OPENINGS)
    google, stripe = in_discover()
    assert "Restore" in decide(client, f"dismiss:{google.id}") and google.status == "dismissed"
    decide(client, f"restore:{google.id}")
    assert google.status == "pending" and google.decided_at is None
    decide(client, "dismiss-selected", ids=[google.id])
    google.decided_at -= timedelta(days=1)                                                  # dismissed yesterday
    db.session.commit()
    assert [o.id for o in discover.openings(google.day)] == [stripe.id] and discover.days() == [(google.day, 1, 1)]
    page = upload(client, IMPORT, OPENINGS).get_data(as_text=True)                          # listed again: it stays gone
    assert "0 new openings · 2 already there" in page and "Software Engineer III" not in page
    assert Application.query.count() == 0


def test_kept_openings_leave_discover_at_midnight(client):
    """#121: off the page the next day, still in Applications, and not listed again."""
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, OPENINGS)
    google, stripe = in_discover()
    decide(client, f"keep:{google.id}")
    assert discover.openings(google.day) == [google, stripe]                                # kept today
    google.decided_at -= timedelta(days=1)                                                  # kept yesterday
    db.session.commit()
    assert discover.openings(google.day) == [stripe] and discover.days() == [(google.day, 1, 1)]
    page = upload(client, IMPORT, OPENINGS).get_data(as_text=True)
    assert "0 new openings · 2 already there" in page and "Software Engineer III" not in page
    assert "Software Engineer III" in client.get("/dreamlist/").get_data(as_text=True)


def test_an_opening_is_listed_once(client):
    """Not again while its card is in Applications, nor after the card was removed."""
    upload(client, "/dreamlist/targets", TARGETS)
    client.post("/dreamlist/openings", data={"company": "Google", "title": "Software Engineer III", "url": "https://careers.google.com/jobs/1"})
    client.post("/dreamlist/openings", data={"company": "Stripe", "title": "Data Engineer"})         # no link
    upload(client, IMPORT, OPENINGS + [["Stripe", "data engineer", "Austin, TX", "", None], ["Stripe", "Backend Engineer", "Austin, TX", "", None],
                                       ["Stripe", "Backend Engineer", "Austin, TX", "", None]])
    assert [o.role for o in in_discover()] == ["Software Engineer, Payments", "Backend Engineer"]
    payments = in_discover()[0]
    decide(client, f"keep:{payments.id}")
    client.post(f"/dreamlist/cards/{payments.application_id}/delete")                       # "Not interested - remove"
    db.session.expire_all()
    assert payments.application is None
    assert "Open application" not in client.get("/dreamlist/discover").get_data(as_text=True)
    upload(client, IMPORT, OPENINGS)
    assert len(in_discover()) == 2 and Application.query.count() == 2


def test_keep_uses_the_card_you_added_by_hand_meanwhile(client):
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, [OPENINGS[0], ["Stripe", "Backend Engineer", "Austin, TX", "", None]])
    client.post("/dreamlist/openings", data={"company": "Stripe", "title": "Backend Engineer"})
    decide(client, f"keep:{in_discover()[0].id}")
    assert Application.query.count() == 1 and in_discover()[0].application_id == Application.query.one().id


def test_pasted_rows_import_too(client):
    upload(client, "/dreamlist/targets", TARGETS)
    page = client.post(IMPORT, data={"csv_text": 'Company,Role,Location,Link\nGoogle,Data Engineer,"New York, NY",https://careers.google.com/jobs/7',
                                     "day": "2026-11-26"}, follow_redirects=True).get_data(as_text=True)
    assert "1 new opening for Thu, Nov 26 from pasted rows" in page
    opening, = in_discover()
    assert opening.location == "New York, NY" and str(opening.day) == "2026-11-26"


def test_deciding_nothing_says_so(client):
    assert "Tick at least one opening first." in decide(client, "keep-selected")
    assert "That opening is gone." in decide(client, "keep:99")
    assert client.post("/dreamlist/discover/decide", data={"action": "nonsense"}).status_code == 400


def test_discover_has_leadpursuits_structure(client):
    """#112: the same stylesheet and markup, so the two can't drift apart."""
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, OPENINGS)
    page = client.get("/dreamlist/discover").get_data(as_text=True)
    leads = client.get("/leadpursuit/discover").get_data(as_text=True)
    for shared in ("/core/static/discover.css", 'class="dv-page"', 'class="dv-eyebrow"', 'class="dv-title">Discover<', 'class="dv-import" id="import"',
                   'class="import-form dv-import-form"', 'type="date" name="day"', "Which columns are understood?"):
        assert shared in page and shared in leads, shared
    for piece in ('class="day-tab active"', 'class="dv-table"', "Keep selected", "Dismiss selected"):
        assert piece in page, piece
    assert "Import openings" in page and "Import openings" not in client.get("/dreamlist/").get_data(as_text=True)
    css = client.get("/core/static/discover.css").get_data(as_text=True)
    assert ".dv-table {" in css and ".dv-table {" not in client.get("/leadpursuit/static/css/style.css").get_data(as_text=True)
    old = client.get("/dreamlist/import")                                                   # its address before #112
    assert old.status_code == 302 and old.headers["Location"] == "/dreamlist/discover?import=1"


def test_today_and_the_summary_count_openings_to_review(client):
    import today
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, OPENINGS)
    page = client.get("/").get_data(as_text=True)
    assert "2 new openings to review" in page and "Review new openings" in page and "/dreamlist/discover" in page
    assert today.daily_summary({"dreamlist": {"to_review": 2, "to_apply": 1}})[1].startswith("2 new openings and 1 role to apply to.")


def test_the_next_auto_apply_pass_skips_target_companies(app, client):
    upload(client, "/dreamlist/targets", TARGETS)
    auto_apply_run.load_target_companies()   # what each pass does first
    google = filters.Candidate(source="tsenta", title="Software Engineer", company="Google LLC",
                               url="https://careers.google.com/jobs/9", locations=["New York, NY"])
    verdict = filters.evaluate(google)
    assert not verdict.passed and verdict.category == "target-company"
    assert "DreamList target list" in verdict.reason
    other = filters.Candidate(source="tsenta", title="Software Engineer", company="Initech", url="https://initech.example/1",
                              locations=["New York, NY"], posted_at=datetime.utcnow())
    assert filters.evaluate(other).category != "target-company"
    company = companies.find("Google")
    company.is_target = False
    db.session.commit()
    auto_apply_run.load_target_companies()
    assert filters.evaluate(google).category != "target-company"


def test_closing_a_card_dates_the_opening(client):
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, IMPORT, OPENINGS)
    decide(client, "keep-selected", ids=[o.id for o in in_discover()])
    card = Application.query.filter_by(channel="manual").first()
    client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "closed"})
    assert db.session.get(JobPosting, card.posting_id).closed_at is not None
    client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "saved"})
    assert db.session.get(JobPosting, card.posting_id).closed_at is None


def test_bad_files_say_why(client):
    assert "Upload an .xlsx" in client.post(IMPORT, data={"file": (io.BytesIO(b"x"), "a.pdf")}, follow_redirects=True,
                                            content_type="multipart/form-data").get_data(as_text=True)
    assert "needs a column for: role" in upload(client, IMPORT, [["company"], ["Google"]]).get_data(as_text=True)
    page = client.get("/dreamlist/discover").get_data(as_text=True)
    assert "Your target list is empty" in page
