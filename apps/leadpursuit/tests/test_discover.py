"""Discover (build plan yellow 1). Done when: a day's file imports in one upload,
the Discover tab shows that day's rows with checkboxes that survive a reload,
and Keep puts the company on the board."""
import csv
import io
from datetime import date

from openpyxl import Workbook

from apps.leadpursuit.models import Candidate, Company, Contact, DiscoveryRun, JobOpening, SearchRun


def row(company, name="", email="", linkedin="", url="", title="", person_title=""):
    return {"line": 2, "company": company, "url": url, "name": name, "email": email, "title": title,
            "linkedin": linkedin, "person_title": person_title}


HEADER = ("Company", "Opening title", "Opening link", "Recruiter name", "Recruiter title", "Recruiter email", "Recruiter LinkedIn")


def sheet_bytes(rows, filename):
    """The rows as the file Import a list takes: .csv text, or an .xlsx's first sheet."""
    cells = [(r["company"], r["title"], r["url"], r["name"], r["person_title"], r["email"], r["linkedin"]) for r in rows]
    if filename.endswith(".csv"):
        out = io.StringIO()
        csv.writer(out).writerows([HEADER, *cells])
        return out.getvalue().encode()
    wb = Workbook()
    wb.active.append(HEADER)
    for c in cells:
        wb.active.append(c)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def confirm(client, rows, day=None, filename="leads.xlsx"):
    """Import rows from Discover's Import a list panel; they wait in Discover under `day`."""
    data = {"sheet": (io.BytesIO(sheet_bytes(rows, filename)), filename)}
    if day:
        data["day"] = day
    return client.post("/leadpursuit/discover/import", data=data, content_type="multipart/form-data")


def decide(client, action, ids=(), day="2026-11-26"):
    return client.post("/leadpursuit/discover/decide", data={"day": day, "action": action, "ids": [str(i) for i in ids]})


VERSANA = row("Versana", "David Kamp", "dkamp@versana.io", "https://www.linkedin.com/in/davidkamp",
              "https://jobs.lever.co/versana/1", "DevOps Engineer", "CTO")
COVA = row("Cova", "Jordan Ibe", linkedin="https://www.linkedin.com/in/jordanibe", title="Founding Growth Engineer")


def test_importing_files_rows_in_discover_not_on_the_board(client, app):
    resp = confirm(client, [VERSANA, COVA], day="2026-11-26")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit/discover?day=2026-11-26")
    assert Candidate.query.count() == 2 and Company.query.count() == 0 and Contact.query.count() == 0
    assert "2 new rows for Thu, Nov 26 from leads.xlsx" in client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)


def test_two_uploads_on_different_days_stay_separate(client, app):
    confirm(client, [VERSANA], day="2026-11-25")
    confirm(client, [COVA], day="2026-11-26")
    assert [(c.company, c.day) for c in Candidate.query.order_by(Candidate.id)] == [
        ("Versana", date(2026, 11, 25)), ("Cova", date(2026, 11, 26))]
    page = client.get("/leadpursuit/discover?day=2026-11-25").get_data(as_text=True)
    assert "Versana" in page and "Cova" not in page
    page = client.get("/leadpursuit/discover").get_data(as_text=True)  # the newest day by default
    assert "Cova" in page and "Versana" not in page
    assert page.index("Thu, Nov 26") < page.index("Wed, Nov 25")  # day tabs, newest first


def test_re_uploading_a_days_file_adds_only_new_rows(client, app):
    confirm(client, [VERSANA], day="2026-11-26")
    resp = confirm(client, [VERSANA, COVA], day="2026-11-26")
    assert Candidate.query.count() == 2 and DiscoveryRun.query.count() == 2
    assert "1 new row · 1 already there" in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_the_day_defaults_to_today(client, app):
    confirm(client, [VERSANA])
    confirm(client, [COVA], day="not a date")
    assert {c.day for c in Candidate.query} == {date.today()}


def test_an_xlsx_upload_reads_the_first_sheet_only(client, app):
    """The daily file has a sheet per day, newest first; as the plan says, only the first is read."""
    wb = Workbook()
    header = ("Company", "Opening title", "Opening link", "Recruiter name", "Recruiter title", "Recruiter email", "Recruiter LinkedIn")
    today_sheet = wb.active
    today_sheet.title = "2026-11-26"
    today_sheet.append(header)
    today_sheet.append(("Versana", "DevOps Engineer", "https://jobs.lever.co/versana/1", "David Kamp", "CTO", "dkamp@versana.io", ""))
    older = wb.create_sheet("2026-11-25")
    older.append(header)
    older.append(("Bedrock Robotics", "Data Scientist", "", "Scott Purcell", "Head of TA", "", ""))
    buf = io.BytesIO()
    wb.save(buf)
    resp = client.post("/leadpursuit/discover/import", data={"sheet": (io.BytesIO(buf.getvalue()), "startup_leads.xlsx")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    assert [(c.company, c.day) for c in Candidate.query] == [("Versana", date.today())]
    assert f'type="date" name="day" value="{date.today().isoformat()}"' in client.get("/leadpursuit/discover").get_data(as_text=True)


def test_keep_puts_the_lead_on_the_board_and_survives_a_reload(client, app):
    confirm(client, [VERSANA, COVA], day="2026-11-26")
    versana = Candidate.query.filter_by(company="Versana").one()
    resp = decide(client, f"keep:{versana.id}")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit/discover?day=2026-11-26")

    contact = Contact.query.one()
    assert (contact.full_name, contact.title, contact.email, contact.stage) == ("David Kamp", "CTO", "dkamp@versana.io", "reach")
    assert JobOpening.query.one().title == "DevOps Engineer"
    assert SearchRun.query.one().query_text == "leads.xlsx"  # the company page names the file
    versana = Candidate.query.filter_by(company="Versana").one()
    assert (versana.status, versana.contact_id, versana.company_id) == ("kept", contact.id, contact.company_id)

    page = client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)  # the reload
    assert "Kept" in page and f"/leadpursuit/{contact.id}" in page
    assert page.count('name="ids"') == 1  # only Cova still has a checkbox
    assert "David Kamp" in client.get("/leadpursuit").get_data(as_text=True)


def test_dismiss_keeps_it_off_the_board_and_restore_brings_it_back(client, app):
    confirm(client, [COVA], day="2026-11-26")
    cova = Candidate.query.one()
    decide(client, f"dismiss:{cova.id}")
    assert Candidate.query.one().status == "dismissed" and Contact.query.count() == 0
    page = client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)
    assert "Dismissed" in page and "Restore" in page
    decide(client, f"restore:{cova.id}")
    assert Candidate.query.one().status == "pending"


def test_keep_selected_adds_one_upload_together(client, app):
    jane = row("Stripe", "Jane Doe", "jane@stripe.com", url="https://stripe.com/jobs/1", title="Backend Engineer")
    sam = row("Stripe", "Sam Roe", "sam@stripe.com", url="https://stripe.com/jobs/1", title="Backend Engineer")
    confirm(client, [jane, sam, COVA], day="2026-11-26")
    stripe_ids = [c.id for c in Candidate.query.filter_by(company="Stripe")]
    decide(client, "keep-selected", stripe_ids)
    stripe = Company.query.filter_by(normalized_name="stripe").one()
    assert SearchRun.query.filter_by(company_id=stripe.id).count() == 1        # one import, as /import made
    assert JobOpening.query.filter_by(company_id=stripe.id).count() == 1
    assert sorted(c.full_name for c in Contact.query) == ["Jane Doe", "Sam Roe"]
    assert Candidate.query.filter_by(company="Cova").one().status == "pending"


def test_keeping_twice_adds_nothing_more(client, app):
    confirm(client, [VERSANA], day="2026-11-26")
    versana = Candidate.query.one()
    decide(client, f"keep:{versana.id}")
    decide(client, "keep-selected", [versana.id])
    assert Contact.query.count() == 1 and SearchRun.query.count() == 1


def test_a_company_only_row_keeps_the_company(client, app):
    confirm(client, [row("June Automation", url="https://june.example/jobs/1", title="Founding Engineer")], day="2026-11-26")
    june = Candidate.query.one()
    decide(client, f"keep:{june.id}")
    june = Candidate.query.one()
    assert june.status == "kept" and june.contact_id is None and june.company_id == Company.query.one().id
    assert "Open company" in client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)


def test_selected_actions_need_a_tick(client, app):
    confirm(client, [VERSANA], day="2026-11-26")
    resp = decide(client, "keep-selected", [])
    assert "Tick at least one row first." in client.get(resp.headers["Location"]).get_data(as_text=True)
    assert Candidate.query.one().status == "pending"
    assert decide(client, "explode:1").status_code == 400


def test_empty_discover_and_the_nav(client, app):
    page = client.get("/leadpursuit/discover").get_data(as_text=True)
    assert "No leads yet" in page and 'class="dv-import" id="import" open' in page   # the panel starts open
    assert 'href="/leadpursuit/discover"' in client.get("/leadpursuit").get_data(as_text=True)


def test_dismissed_leads_are_deleted_after_the_day_they_were_dismissed(client, app):
    """#67: after 11:59 PM, the day's dismissed leads go for good; today's, pending and kept ones stay."""
    from datetime import datetime, timedelta
    from apps.leadpursuit.services import discover

    jane = row("Stripe", "Jane Doe", "jane@stripe.com")
    confirm(client, [VERSANA, COVA, jane], day="2026-11-26")
    versana, cova, stripe = (Candidate.query.filter_by(company=c).one() for c in ("Versana", "Cova", "Stripe"))
    decide(client, f"keep:{versana.id}")
    decide(client, f"dismiss:{cova.id}")
    decide(client, f"dismiss:{stripe.id}")
    midnight = datetime.utcnow() - timedelta(minutes=5)          # Cova was dismissed before the day ended...
    Candidate.query.filter_by(id=cova.id).update({"decided_at": midnight - timedelta(hours=3)})
    from apps.leadpursuit.db import db
    db.session.commit()                                         # ...Stripe after it (today)

    assert discover.delete_dismissed(midnight) == 1
    assert sorted(c.company for c in Candidate.query) == ["Stripe", "Versana"]
    assert discover.delete_dismissed(midnight) == 0             # nothing left from before
    assert "Dismissed leads are deleted at midnight." in client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)


def test_the_nightly_cleanup_runs_in_the_worker(app, monkeypatch, tmp_path):
    from apps.leadpursuit import web as lp_web
    started = []
    monkeypatch.setattr(lp_web.DailyJob, "start", lambda self, a: started.append((self.name, self.hour, self.minute)))
    monkeypatch.setattr(lp_web.config, "LEADS_INBOX_TOKEN", "")
    from app import create_app
    from tests.dbutil import fresh_url
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=True)
    assert ("dismissed cleanup", 0, 0) in started
