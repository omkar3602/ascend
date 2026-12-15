"""The daily report (#165): one New York day of hourly runs, counted once per job, as a PDF."""
import json
import os
from datetime import date, datetime, timedelta

import pytest

from app import create_app
from apps.autoapply.automation import daily_report as rep
from apps.autoapply.db import db
from apps.autoapply.models import AutoApplyDecision, AutoApplyRun
from core import settings
from tests.dbutil import fresh_url

DAY = date(2026, 12, 14)                       # a Monday; New York is UTC-5


def utc(hour, minute=0, day=DAY):
    """Naive UTC for a New York wall-clock time on `day`."""
    return datetime(day.year, day.month, day.day, hour, minute) + timedelta(hours=5)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(rep, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(rep, "to_pdf", lambda html: b"%PDF-fake\n" + html.encode())
    monkeypatch.setattr(rep, "_last_check", None)
    app = create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path), "TESTING": True}, background=False, apps=["autoapply"])
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


def run_at(when, dry=False):
    run = AutoApplyRun(started_at=when, trigger="schedule", dry_run=dry, status="done")
    db.session.add(run)
    db.session.flush()
    return run


def decide(run, company, title="Software Engineer", verdict="skip", category=None, action="none", reason=None, url=None, at=None, source="tsenta"):
    d = AutoApplyDecision(run_id=run.id, created_at=at or run.started_at, source=source, company=company, title=title,
                          url=url if url is not None else f"https://{company.lower().replace(' ', '')}.example/jobs/{title.replace(' ', '-')}",
                          verdict=verdict, category=category, action=action, reason=reason)
    db.session.add(d)
    db.session.flush()
    return d


def slices(data):
    return {s["key"]: (s["jobs"], s["companies"]) for s in data["slices"]}


def test_a_job_seen_every_hour_counts_once_by_how_it_ended(app):
    r9, r10, r11 = run_at(utc(9)), run_at(utc(10)), run_at(utc(11))
    for r in (r9, r10, r11):                                  # skipped all day: counted once, by the last reason
        decide(r, "Acme", category="recency" if r is not r11 else "title")
    decide(r9, "Beta", verdict="pass", action="capped")       # over the limit at 9, applied at 10, a duplicate at 11
    decide(r10, "Beta", verdict="pass", action="applied")
    decide(r11, "Beta", category="duplicate")
    db.session.commit()
    data = rep.build(DAY)
    assert (data["jobs"], data["companies"], data["runs"]) == (2, 2, 3)
    assert slices(data) == {"applied": (1, 1), "title": (1, 1)}
    assert data["slices"][0]["key"] == "applied" and data["slices"][0]["label"] == "Applied"   # applied always first
    assert [a["company"] for a in data["applied"]] == ["Beta"] and data["applied"][0]["status"] == "Sent"
    assert (data["applied_jobs"], data["applied_companies"], data["skipped_companies"]) == (1, 1, 1)


def test_a_company_with_one_application_is_not_counted_as_skipped(app):
    r = run_at(utc(9))
    decide(r, "Walmart Inc.", title="Data Engineer", verdict="pass", action="needs_you")
    decide(r, "WALMART", title="Senior Staff Engineer", category="experience", reason="asks for 8+ years")
    decide(r, "Globex", category="sponsorship")
    db.session.commit()
    data = rep.build(DAY)
    assert data["companies"] == 2 and data["skipped_companies"] == 1             # Walmart's names are one company
    assert slices(data) == {"applied": (1, 1), "experience": (1, 1), "sponsorship": (1, 1)}
    assert data["applied"][0]["status"] == "Waiting on you"
    labels = {s["key"]: s["label"] for s in data["slices"]}
    assert labels["experience"] == "Too senior (over 5 years)" and labels["sponsorship"] == "No sponsorship"


def test_failed_and_already_applied_attempts_are_their_own_slices(app):
    r = run_at(utc(9))
    decide(r, "One", verdict="pass", action="rejected")
    decide(r, "Two", verdict="pass", action="failed")
    decide(r, "Three", verdict="pass", action="already_applied")
    decide(r, "Four", category="some-new-rule")
    db.session.commit()
    data = rep.build(DAY)
    assert slices(data) == {"failed": (2, 2), "already_applied": (1, 1), "some-new-rule": (1, 1)}
    assert {s["key"]: s["label"] for s in data["slices"]}["some-new-rule"] == "Some new rule"   # an unknown reason still shows
    assert data["applied_jobs"] == 0 and data["skipped_companies"] == 4


def test_rejections_are_listed_with_their_dates(app):
    r = run_at(utc(9))
    decide(r, "Procore", category="recent-rejection", reason="Procore sent you a rejection on Dec 10 - skipped until Dec 24")
    decide(r, "Expedia", title="SDE II", category="recent-rejection", reason="Expedia sent you a rejection on Dec 8 - skipped until Dec 22")
    decide(r, "Expedia", title="SDE III", category="recent-rejection", reason="Expedia sent you a rejection on Dec 8 - skipped until Dec 22")
    later = run_at(utc(13))                                   # by 1 PM they're all over 3 hours old
    for company, title in (("Procore", "Software Engineer"), ("Expedia", "SDE II"), ("Expedia", "SDE III")):
        decide(later, company, title=title, category="recency")
    decide(later, "Initech", category="recency")              # only ever too old: that's its reason
    db.session.commit()
    data = rep.build(DAY)
    assert slices(data) == {"recent-rejection": (3, 2), "recency": (1, 1)}
    assert [(x["company"], x["title"], x["rejected_on"], x["until"]) for x in data["rejections"]] == [
        ("Expedia", "SDE II", "Dec 8", "Dec 22"), ("Expedia", "SDE III", "Dec 8", "Dec 22"), ("Procore", "Software Engineer", "Dec 10", "Dec 24")]
    assert data["rejected_companies"] == 2
    html = rep.render(data)
    assert "Skipped because of a rejection in the last 14 days (3 jobs, 2 companies)" in html
    assert "<td>Dec 10</td>" in html and "<td>Dec 24</td>" in html


def test_the_day_is_the_new_york_day(app):
    late = run_at(utc(23, 30))                                # 04:30 UTC the next day, still Dec 14 in New York
    early_next = run_at(utc(0, 30, day=DAY + timedelta(days=1)))
    before = run_at(utc(23, 30, day=DAY - timedelta(days=1)))
    decide(late, "Late", category="title")
    decide(early_next, "Tomorrow", category="title")
    decide(before, "Yesterday", category="title")
    db.session.commit()
    data = rep.build(DAY)
    assert [n for s in data["slices"] for n, _ in s["listed"]] == ["Late"]


def test_real_runs_win_over_dry_runs_and_a_dry_day_says_so(app):
    run_at(utc(8), dry=True)
    decide(AutoApplyRun.query.one(), "Dry", verdict="pass", action="would_apply")
    real = run_at(utc(9))
    decide(real, "Real", category="title")
    db.session.commit()
    data = rep.build(DAY)
    assert data["dry_run"] is False and data["runs"] == 1 and data["jobs"] == 1
    other = DAY - timedelta(days=3)
    dry = run_at(utc(9, day=other), dry=True)
    decide(dry, "Dry", verdict="pass", action="would_apply")
    db.session.commit()
    data = rep.build(other)
    assert data["dry_run"] is True and slices(data) == {"would_apply": (1, 1)} and data["applied"][0]["status"] == "Would apply (dry run)"
    assert "Dry run: nothing was applied" in rep.render(data)


def test_a_day_without_runs_is_an_empty_report(app):
    data = rep.build(DAY)
    assert (data["jobs"], data["slices"], data["dry_run"]) == (0, [], False)
    assert "No jobs were looked at this day." in rep.render(data)


def test_the_pie_is_drawn_clockwise_and_one_slice_is_a_circle(app):
    one = rep.pie_paths([{"jobs": 3, "share": 1.0, "colour": "#111"}])
    assert len(one) == 1 and one[0][1].count(" a ") == 2                         # two half arcs: a full circle
    paths = rep.pie_paths([{"jobs": 3, "share": 0.75, "colour": "#111"}, {"jobs": 1, "share": 0.25, "colour": "#222"}])
    assert [c for c, _ in paths] == ["#111", "#222"]
    assert paths[0][1].startswith("M 110 110 L 110.00 10.00 A 100 100 0 1 1")   # from 12 o'clock, the big arc flag on 75%
    assert " 0 0 1 110.00 10.00 Z" in paths[1][1]                                # and back round to 12 o'clock
    assert rep.pie_paths([{"jobs": 0, "share": 0, "colour": "#111"}, {"jobs": 2, "share": 1.0, "colour": "#222"}])[0][0] == "#222"


def test_a_long_list_of_companies_shows_the_ones_with_the_most_jobs(app, monkeypatch):
    monkeypatch.setattr(rep, "LIST_ALL_UP_TO", 3)
    monkeypatch.setattr(rep, "LIST_TOP", 2)
    r = run_at(utc(9))
    for name, jobs in (("Big", 3), ("Mid", 2), ("Small", 1), ("Tiny", 1)):
        for n in range(jobs):
            decide(r, name, title=f"Role {n}", category="title")
    db.session.commit()
    data = rep.build(DAY)
    s = data["slices"][0]
    assert (s["jobs"], s["companies"], s["listed"], s["more"]) == (7, 4, [("Big", 3), ("Mid", 2)], 2)
    html = rep.render(data)
    assert ">100.0%<" in html
    assert "Big (3), Mid (2)" in html and "and 2 more" in html and "Not a target role: 7 jobs at 4 companies" in html


def test_saving_keeps_the_pdf_and_its_summary_and_lists_them_newest_first(app):
    for day in (DAY - timedelta(days=1), DAY):
        decide(run_at(utc(9, day=day)), "Acme", verdict="pass", action="applied")
    db.session.commit()
    rep.save(DAY - timedelta(days=1))
    summary = rep.save(DAY)
    assert summary["applied_jobs"] == 1 and summary["day"] == "2026-12-14"
    with open(rep.saved_pdf(DAY), "rb") as fh:
        assert fh.read().startswith(b"%PDF")
    assert [r["day"] for r in rep.saved()] == ["2026-12-14", "2026-12-13"]
    assert rep.saved()[0]["companies"] == 1 and rep.saved_pdf(DAY + timedelta(days=1)) is None
    assert not [f for f in os.listdir(rep.REPORT_DIR) if f.endswith(".tmp")]
    os.remove(os.path.join(rep.REPORT_DIR, "2026-12-14.json"))                     # a summary lost: the PDF still lists
    assert rep.saved()[0]["day"] == "2026-12-14"


def test_a_day_is_due_at_945_pm_new_york_time(app):
    """Ready by 10 PM (#165): the 9:45 report covers the runs up to then."""
    assert rep.due_at(DAY) == datetime(2026, 12, 15, 2, 45)                         # 9:45 PM EST is 02:45 UTC
    assert rep.due_at(date(2026, 7, 1)) == datetime(2026, 7, 2, 1, 45)              # and 01:45 UTC in summer (EDT)
    for day in (DAY, DAY - timedelta(days=1), DAY - timedelta(days=13), DAY - timedelta(days=14)):
        run_at(utc(9, day=day))
    db.session.commit()
    before = utc(21, 44)
    assert rep.days_without_report(before) == [DAY - timedelta(days=13), DAY - timedelta(days=1)]   # Dec 14 isn't due yet
    at = utc(21, 45)
    assert rep.days_without_report(at) == [DAY - timedelta(days=13), DAY - timedelta(days=1), DAY]  # Nov 30 is past the 14 days kept
    rep.save(DAY - timedelta(days=1))
    rep.save(DAY)
    assert rep.days_without_report(at) == [DAY - timedelta(days=13)]
    run_at(utc(22))                                                                  # the 10 PM run comes after it
    db.session.commit()
    assert rep.days_without_report(utc(23, 30)) == [DAY - timedelta(days=13)]       # and doesn't make it due again


def test_the_worker_saves_missing_days_when_the_switch_is_on(app, monkeypatch):
    monkeypatch.setattr(rep, "days_without_report", lambda now=None: [DAY])
    settings.set(rep.SETTING, False)
    assert rep.report_tick(app, now=1000) == [] and rep.saved() == []
    settings.set(rep.SETTING, True)
    assert rep.report_tick(app, now=1100) == []                                     # waits CHECK_INTERVAL_S between checks
    assert rep.report_tick(app, now=1000 + rep.CHECK_INTERVAL_S) == [DAY] and rep.saved_pdf(DAY)


def test_a_failure_waits_for_the_next_check(app, monkeypatch):
    monkeypatch.setattr(rep, "days_without_report", lambda now=None: [DAY - timedelta(days=1), DAY])
    def boom(html):
        raise RuntimeError("no Chrome")
    monkeypatch.setattr(rep, "to_pdf", boom)
    assert rep.report_tick(app, now=0) == [] and rep.saved() == []


def test_the_switch_is_on_by_default():
    assert settings.BY_KEY[rep.SETTING].default is True and settings.BY_KEY[rep.SETTING].app == "autoapply"


def test_the_reports_page_lists_saved_reports_and_days_to_make(app, monkeypatch):
    decide(run_at(utc(9)), "Acme", verdict="pass", action="applied")
    db.session.commit()
    rep.save(DAY)
    monkeypatch.setattr(rep, "days_without_report", lambda now=None: [DAY - timedelta(days=1)])
    client = app.test_client()
    page = client.get("/autoapply/history/auto/reports").get_data(as_text=True)
    assert "Daily reports" in page and "Mon, Dec 14, 2026" in page and 'href="/autoapply/history/auto/reports/2026-12-14.pdf"' in page
    assert 'action="/autoapply/history/auto/reports/2026-12-13"' in page and "Today so far (PDF)" in page
    pdf = client.get("/autoapply/history/auto/reports/2026-12-14.pdf")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf" and pdf.data.startswith(b"%PDF")
    assert client.get("/autoapply/history/auto/reports/2026-12-01.pdf").status_code == 404      # not saved, not today
    assert client.get("/autoapply/history/auto/reports/nonsense.pdf").status_code == 404


def test_today_so_far_is_made_on_request_and_not_kept(app, monkeypatch):
    monkeypatch.setattr(rep, "ny_today", lambda now_utc=None: DAY)
    decide(run_at(utc(9)), "Acme", verdict="pass", action="applied")
    db.session.commit()
    res = app.test_client().get("/autoapply/history/auto/reports/2026-12-14.pdf")
    assert res.status_code == 200 and b"Acme" in res.data and "so-far" in res.headers["Content-Disposition"]
    assert rep.saved() == []
    monkeypatch.setattr(rep, "to_pdf", lambda html: (_ for _ in ()).throw(RuntimeError("no Chrome")))
    res = app.test_client().get("/autoapply/history/auto/reports/2026-12-14.pdf")
    assert res.status_code == 503 and "no Chrome" in res.get_data(as_text=True)


def test_a_missing_day_can_be_made_by_hand(app, monkeypatch):
    monkeypatch.setattr(rep, "days_without_report", lambda now=None: [DAY])
    client = app.test_client()
    assert client.post("/autoapply/history/auto/reports/2026-12-10").status_code == 404       # not one of them
    res = client.post("/autoapply/history/auto/reports/2026-12-14")
    assert res.status_code == 302 and rep.saved_pdf(DAY)
    monkeypatch.setattr(rep, "to_pdf", lambda html: (_ for _ in ()).throw(RuntimeError("no Chrome")))
    monkeypatch.setattr(rep, "days_without_report", lambda now=None: [DAY - timedelta(days=1)])
    res = client.post("/autoapply/history/auto/reports/2026-12-13")
    assert res.status_code == 302 and "failed=2026-12-13" in res.headers["Location"]
    assert "Couldn't make the report for 2026-12-13" in client.get(res.headers["Location"]).get_data(as_text=True)


def test_auto_history_and_hourly_runs_link_to_the_reports_without_a_new_tab(app):
    client = app.test_client()
    for page in ("/autoapply/history/auto", "/autoapply/history/auto/runs"):
        html = client.get(page).get_data(as_text=True)
        assert 'href="/autoapply/history/auto/reports">Daily reports</a>' in html, page
        nav = html[html.index('<nav class="tabs">'):html.index("</nav>", html.index('<nav class="tabs">'))]
        assert "reports" not in nav, page                                           # not a tab


def test_a_real_pdf_when_chrome_is_here(app, monkeypatch):
    """Prints with the real Chrome; skipped where there is none (CI)."""
    monkeypatch.undo()
    decide(run_at(utc(9)), "Acme", verdict="pass", action="applied")
    decide(run_at(utc(10)), "Globex", category="sponsorship")
    db.session.commit()
    try:
        pdf = rep.to_pdf(rep.render(rep.build(DAY)))
    except Exception as exc:
        pytest.skip(f"no Chrome for Playwright: {exc}")
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
