"""Discover (build plan yellow 1). Done when: a day's file imports in one upload,
the Discover tab shows that day's rows with checkboxes that survive a reload,
and Keep puts the company on the board."""
import csv
import io
from datetime import date

from openpyxl import Workbook

from apps.leadpursuit.models import Candidate, Company, Contact, DiscoveryRun, JobOpening, SearchRun
from apps.leadpursuit.services.dedupe import merge_companies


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
    assert SearchRun.query.filter_by(company_id=stripe.id).count() == 1        # one import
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
    assert "Nothing to review" in page and 'class="dv-import" id="import" open' in page   # the panel starts open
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
    assert "Kept and dismissed leads leave this page at midnight." in client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)


def test_kept_leads_leave_discover_at_midnight(client, app):
    """#121: shown for the rest of the day they were kept, then off the page; still on the board,
    and not listed again if that day's file is imported again."""
    from datetime import timedelta
    from apps.leadpursuit.db import db
    from apps.leadpursuit.services import discover

    confirm(client, [VERSANA, COVA], day="2026-11-26")
    versana = Candidate.query.filter_by(company="Versana").one()
    decide(client, f"keep:{versana.id}")
    just_before = discover.start_of_today() - timedelta(seconds=1)
    page = lambda: client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)
    Candidate.query.filter_by(id=versana.id).update({"decided_at": discover.start_of_today()}); db.session.commit()
    assert "Versana" in page() and discover.days() == [(date(2026, 11, 26), 2, 1)]            # kept today
    Candidate.query.filter_by(id=versana.id).update({"decided_at": just_before}); db.session.commit()
    assert "Versana" not in page() and "Cova" in page() and discover.days() == [(date(2026, 11, 26), 1, 1)]
    assert "David Kamp" in client.get("/leadpursuit").get_data(as_text=True)
    assert discover.delete_dismissed(discover.start_of_today()) == 0 and Candidate.query.count() == 2   # hidden, not deleted
    confirm(client, [VERSANA], day="2026-11-26")
    assert Candidate.query.count() == 2 and discover.pending_count() == 1

    decide(client, f"keep:{Candidate.query.filter_by(company='Cova').one().id}")
    Candidate.query.update({"decided_at": just_before}); db.session.commit()
    assert discover.days() == [] and "Nothing to review" in client.get("/leadpursuit/discover").get_data(as_text=True)


def test_the_nightly_cleanup_runs_in_the_worker(app, monkeypatch, tmp_path):
    from apps.leadpursuit import web as lp_web
    started = []
    monkeypatch.setattr(lp_web.DailyJob, "start", lambda self, a: started.append((self.name, self.hour, self.minute)))
    monkeypatch.delenv("LEADS_INBOX_TOKEN", raising=False)
    from app import create_app
    from tests.dbutil import fresh_url
    # Only this app: the others' real workers would start, never stop, and lock the next tests' tables (#175).
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=True, apps=["leadpursuit"])
    assert ("dismissed cleanup", 0, 0) in started


SEARCH = "https://www.linkedin.com/search/results/people/?keywords=Ahmed%20Allam%20Strix"


def test_a_linkedin_link_that_comes_later_fills_the_row_and_the_lead(client, app):
    """#78: Duet's first file had no link, its rewrite a LinkedIn search. The row and the kept lead get it, nothing is
    duplicated, and what was already there stays."""
    import html
    first = row("Strix", "Ahmed Allam", "hi@usestrix.com", title="Product Engineer")
    other = row("Henry AI", "Sammy G", "s@henry.example", "https://www.linkedin.com/in/sammy")
    confirm(client, [first, other], day="2026-11-28")
    ids = [str(c.id) for c in Candidate.query.order_by(Candidate.id)]
    decide(client, "keep-selected", ids, day="2026-11-28")
    ahmed = Contact.query.filter_by(full_name="Ahmed Allam").one()
    assert ahmed.linkedin_url is None and ahmed.via == "email"
    confirm(client, [{**first, "linkedin": SEARCH}, {**other, "linkedin": "https://www.linkedin.com/in/someone-else"}], day="2026-11-28")
    assert Candidate.query.count() == 2 and Contact.query.count() == 2
    ahmed = Contact.query.filter_by(full_name="Ahmed Allam").one()
    assert ahmed.linkedin_url == SEARCH and ahmed.via == "both"
    assert Candidate.query.filter_by(company="Strix").one().linkedin_url == SEARCH
    assert Contact.query.filter_by(full_name="Sammy G").one().linkedin_url == "https://www.linkedin.com/in/sammy"   # not changed
    for path in ("/leadpursuit", f"/leadpursuit/{ahmed.id}", f"/leadpursuit/companies/{ahmed.company_id}"):
        assert f'href="{SEARCH}"' in html.unescape(client.get(path).get_data(as_text=True)), path


def test_linkedin_shows_beside_an_email(client, app):
    """#78: an email used to hide it - on a phone in Discover, and on the board when the lead's "via" is email."""
    from apps.leadpursuit.db import db
    confirm(client, [row("Strix", "Ahmed Allam", "hi@usestrix.com", SEARCH)], day="2026-11-28")
    page = client.get("/leadpursuit/discover?day=2026-11-28").get_data(as_text=True)
    reach = page[page.index('class="dv-reach"'):].split("</td>")[0]
    assert "Email found" in reach and f'<a class="dv-chip" href="{SEARCH}"' in reach
    css = client.get("/leadpursuit/static/css/style.css").get_data(as_text=True)
    assert "dv-link" not in css
    decide(client, f"keep:{Candidate.query.one().id}", day="2026-11-28")
    contact = Contact.query.one()
    contact.via = "email"
    db.session.commit()
    for path in ("/leadpursuit", f"/leadpursuit/companies/{contact.company_id}"):
        html = client.get(path).get_data(as_text=True)
        assert f'class="tag tag-via" href="{SEARCH}"' in html and ">Email<" in html, path


def test_a_lead_kept_from_discover_can_be_deleted(client, app):
    """#119: the Discover row stays Kept, and offers the company instead of the lead."""
    confirm(client, [VERSANA], day="2026-11-26")
    decide(client, f"keep:{Candidate.query.one().id}")
    contact_id = Contact.query.one().id
    assert client.post(f"/leadpursuit/{contact_id}/delete").status_code == 302
    versana = Candidate.query.one()
    assert Contact.query.count() == 0 and (versana.status, versana.contact_id) == ("kept", None)
    page = client.get("/leadpursuit/discover?day=2026-11-26").get_data(as_text=True)
    assert "Open company" in page and "Open lead" not in page


def test_clearing_to_reach_out_includes_leads_kept_from_discover(client, app):
    confirm(client, [VERSANA, COVA], day="2026-11-26")
    decide(client, "keep-selected", [c.id for c in Candidate.query])
    assert Contact.query.count() == 2 and client.post("/leadpursuit/clear-reach").status_code == 302
    assert Contact.query.count() == 0 and [(c.status, c.contact_id) for c in Candidate.query] == [("kept", None)] * 2


def test_merging_companies_moves_a_duplicate_leads_discover_row(client, app):
    confirm(client, [VERSANA, row("Versana Payments", "David Kamp", "dkamp@versana.io")], day="2026-11-26")
    for name in ("Versana", "Versana Payments"):
        decide(client, f"keep:{Candidate.query.filter_by(company=name).one().id}")
    target, source = (Company.query.filter_by(name=name).one() for name in ("Versana", "Versana Payments"))
    merge_companies(source.id, target.id)
    kept = Contact.query.one()
    assert {(c.contact_id, c.company_id) for c in Candidate.query} == {(kept.id, kept.company_id)}
