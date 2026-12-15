"""Today, the suite home at /."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import today
from tests.dbutil import fresh_url
from app import create_app
from apps.autoapply import config as autoapply_cfg
from apps.autoapply.models import AutoApplyDecision, AutoApplyRun, Job
from apps.autoapply.today import next_run_utc
from apps.leadpursuit.models import ACT_REPLY, Candidate, Company, Contact, DiscoveryRun, LeadActivity, SearchRun
from apps.tailorkit.services import jobs as tailor_jobs
from core.db import db

NY = ZoneInfo("America/New_York")


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()  # startup never builds tables; tests/test_migrations.py checks migrations match these
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def no_tailored_resumes(monkeypatch):
    monkeypatch.setattr(tailor_jobs, "all_jobs", lambda: [])


def _lead(name, stage, follow_up_on=None, company="Acme"):
    co = Company.query.filter_by(name=company).first() or Company(name=company, normalized_name=company.lower(), on_leads_board=True)
    db.session.add(co)
    db.session.flush()
    run = SearchRun(company_id=co.id, kind="import", query_text="t", status="completed")
    db.session.add(run)
    db.session.flush()
    c = Contact(company_id=co.id, first_surfaced_run_id=run.id, dedupe_key=name, full_name=name, stage=stage,
                follow_up_on=follow_up_on)
    db.session.add(c)
    db.session.commit()
    return c


def _ny_to_utc(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)


def test_home_is_today_with_the_five_item_nav(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "<h1>Today</h1>" in html
    for href in ('href="/"', 'href="/leadpursuit"', 'href="/dreamlist/"', 'href="/tailorkit/resume/"', 'href="/autoapply/swipe"'):
        assert href in html, href
    # Today, LeadPursuit, DreamList, TailorKit, AutoApply, in that order
    sidebar = html[html.index('class="as-sidebar"'):html.index("</nav>")]
    order = [sidebar.index(label) for label in ("Today", "LeadPursuit", "DreamList", "TailorKit", "AutoApply")]
    assert order == sorted(order)
    assert 'href="/" aria-current="page"' in html
    assert 'href="/core/static/ascend.css"' in html and 'rel="manifest" href="/core/static/manifest.json"' in html


def test_every_autoapply_page_keeps_its_path(client):
    for path in ("/autoapply/swipe", "/autoapply/history", "/autoapply/history/auto", "/autoapply/history/auto/runs", "/autoapply/jobs/jobright", "/autoapply/settings", "/sw.js"):
        assert client.get(path).status_code == 200, path


def test_cards_show_each_apps_numbers(client, monkeypatch):
    today_ny = datetime.now(NY).date()
    _lead("Rae Reach", "reach")
    _lead("Ray Reach", "reach")
    _lead("Dee Due", "contacted", follow_up_on=today_ny - timedelta(days=1), company="Globex")
    _lead("Fay Follow", "follow")
    _lead("Nat NotYet", "contacted", follow_up_on=today_ny + timedelta(days=3))
    replier = _lead("Rex Reply", "replied")
    db.session.add(LeadActivity(contact_id=replier.id, kind=ACT_REPLY, happened_at=datetime.utcnow() - timedelta(days=2), text="hi"))
    db.session.add(LeadActivity(contact_id=replier.id, kind=ACT_REPLY, happened_at=datetime.utcnow() - timedelta(days=9), text="old"))
    upload = DiscoveryRun(day=today_ny, filename="leads.xlsx")
    db.session.add(upload)
    db.session.flush()
    for i, status in enumerate(("pending", "pending", "kept")):
        db.session.add(Candidate(run_id=upload.id, day=today_ny, company=f"Co{i}", dedupe_key=f"co{i}", status=status))

    run = AutoApplyRun(dry_run=False, status="done")
    db.session.add(run)
    db.session.flush()
    db.session.add(AutoApplyDecision(run_id=run.id, verdict="pass", action="applied", company="Initech", created_at=datetime.utcnow()))
    db.session.add(Job(source="tsenta", external_id="q1", title="SWE", company="Initech", job_url="https://initech.example/1",
                       status="needs_review", applied_via="auto", status_changed_at=datetime.utcnow()))
    db.session.commit()
    monkeypatch.setattr(tailor_jobs, "all_jobs", lambda: [
        {"id": "b", "status": "failed", "company": "Broken", "created_at": datetime.now().isoformat()},
        {"id": "a", "status": "done", "company": "Globex", "role": "SWE", "created_at": datetime.now().isoformat()},
    ])

    html = client.get("/").get_data(as_text=True)
    assert "2 new leads to review" in html and "2 waiting in Discover" in html  # the kept one isn't counted
    assert "2 follow-ups due today" in html  # Dee (date passed) and Fay; not Nat
    assert "1 reply in the last 7 days" in html
    assert f"1 of {60} applied today" in html
    assert "Last tailored: Globex, today" in html  # the latest finished run, not the failed one
    assert "Answer Tsenta&#39;s questions" in html and "1 application waiting on you" in html
    assert "Dee Due, Globex" in html and "Fay Follow, Acme" in html and "Nat NotYet" not in html


def test_today_only_reads(client):
    due = _lead("Dee Due", "contacted", follow_up_on=date.today() - timedelta(days=1))
    client.get("/")
    db.session.expire_all()
    assert db.session.get(Contact, due.id).stage == "contacted"  # the board moves it; Today doesn't


def test_an_empty_suite_says_so(client):
    html = client.get("/").get_data(as_text=True)
    assert "0 new leads to review" in html and "No runs yet" in html
    assert "Paste a job description to start" in html and "Nothing is waiting on you." in html


def test_one_failing_app_does_not_break_the_page(client, monkeypatch):
    def broken():
        raise RuntimeError("boom")
    monkeypatch.setitem(today.SUMMARIES, "tailorkit", broken)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Couldn't load TailorKit just now." in html and "new leads to review" in html


def test_dry_run_is_flagged_on_the_autoapply_card(client, monkeypatch):
    monkeypatch.setattr(autoapply_cfg, "dry_run", lambda: True)
    assert ">dry run<" in client.get("/").get_data(as_text=True)
    monkeypatch.setattr(autoapply_cfg, "dry_run", lambda: False)
    assert ">dry run<" not in client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("now, expected", [
    ((2026, 11, 26, 17, 30), (2026, 11, 26, 18)),  # next top of the hour
    ((2026, 11, 26, 18, 0), (2026, 11, 26, 19)),   # a slot that just fired isn't "next"
    ((2026, 11, 26, 21, 30), (2026, 11, 27, 6)),   # after 9 PM (the last run, #165): 6 AM tomorrow
    ((2026, 11, 26, 20, 30), (2026, 11, 26, 21)),   # 9 PM is the last
    ((2026, 11, 27, 5, 10), (2026, 11, 27, 6)),    # before 6 AM: 6 AM today
    ((2026, 11, 27, 23, 30), (2026, 11, 30, 6)),   # Friday night: Monday (#109)
    ((2026, 11, 28, 12, 0), (2026, 11, 30, 6)),    # Saturday: Monday
    ((2026, 10, 30, 23, 30), (2026, 11, 2, 6)),    # across the end of daylight saving time, over a weekend
])
def test_next_run_is_the_next_scheduled_slot(now, expected):
    assert next_run_utc(_ny_to_utc(*now)) == _ny_to_utc(*expected)


def test_times_read_as_new_york_wall_time():
    now = _ny_to_utc(2026, 11, 26, 17, 30)
    assert today.when_utc(_ny_to_utc(2026, 11, 26, 17, 0), now) == "5 PM"
    assert today.when_utc(_ny_to_utc(2026, 11, 26, 17, 4), now) == "5:04 PM"
    assert today.when_utc(_ny_to_utc(2026, 11, 27, 6, 0), now) == "tomorrow 6 AM"
    assert today.when_local(datetime(2026, 11, 25, 9), today=date(2026, 11, 26)) == "yesterday"
    assert today.when_local(datetime(2026, 11, 2, 9), today=date(2026, 11, 26)) == "Nov 2"


def test_dreamlist_is_the_board_since_red_2(client):
    assert client.get("/dreamlist").status_code == 308
    resp = client.get("/dreamlist/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "<h1>Applications</h1>" in html and "Applied by hand" not in html and "Coming soon" not in html and 'href="/dreamlist/" aria-current="page"' in html
    assert "0 roles to apply to" in client.get("/").get_data(as_text=True)


def test_shell_stylesheet_has_both_themes(client):
    css = client.get("/core/static/shell.css").get_data(as_text=True)
    assert "--as-page: #F7F6F2" in css and "prefers-color-scheme: dark" in css and "--as-page: #0F1217" in css
    assert ":root.as-theme-dark" in css and ":root.as-theme-light" in css  # Today's toggle (Phase 1d) can override the system


def test_today_shows_only_the_apps_that_are_mounted():
    app = create_app({"TESTING": True}, background=False, apps=["tailorkit"])
    html = app.test_client().get("/").get_data(as_text=True)
    assert "Tailor a resume" in html and "to review" not in html and "applied today" not in html
    assert 'href="/tailorkit/resume/"' in html and 'href="/leadpursuit"' not in html


def test_up_next_is_one_table_per_app_without_an_app_column(client):
    from today import by_app

    rows = [("Review new leads", "2 waiting in Discover", "leadpursuit", "LeadPursuit", "/a"),
            ("Answer Tsenta's questions", "1 application waiting on you", "autoapply", "AutoApply", "/b"),
            ("Follow up", "Dee Due, Globex", "leadpursuit", "LeadPursuit", "/c")]
    assert by_app(rows) == [
        ("leadpursuit", "LeadPursuit", [("Review new leads", "2 waiting in Discover", "/a"), ("Follow up", "Dee Due, Globex", "/c")]),
        ("autoapply", "AutoApply", [("Answer Tsenta's questions", "1 application waiting on you", "/b")]),
    ]

    due = _lead("Dee Due", "contacted", follow_up_on=date.today() - timedelta(days=1))
    assert due
    html = client.get("/").get_data(as_text=True)
    section = html[html.index('id="up-next"'):html.index("</section>", html.index('id="up-next"'))]
    assert "<th>App</th>" not in section
    assert section.count('class="up-next-app app-leadpursuit">LeadPursuit</h3>') == 1
    assert "Dee Due" in section


def test_today_so_far_counts_since_midnight_new_york(client):
    """#142: leads messaged and DreamList applications, since midnight New York time."""
    from apps.leadpursuit.models import ACT_OUTREACH
    from core.models import CHANNEL_MANUAL, Application, JobPosting, ResumeVersion
    since = today.day_start_utc()
    now, before = datetime.utcnow(), since - timedelta(minutes=1)
    sam, kim, old = _lead("Sam Roe", "contacted"), _lead("Kim Lee", "contacted"), _lead("Old Lead", "contacted")
    for who, when in ((sam, now), (sam, now), (kim, now), (old, before)):   # Sam twice is one lead
        db.session.add(LeadActivity(contact_id=who.id, kind=ACT_OUTREACH, happened_at=when, text="hi"))
    db.session.add(LeadActivity(contact_id=old.id, kind=ACT_REPLY, happened_at=now, text="a reply isn't you messaging"))
    for i, applied in enumerate((now, now, before, None)):
        posting = JobPosting(source="dreamlist", company_name="Acme", title=f"Role {i}")
        db.session.add(posting)
        db.session.flush()
        db.session.add(Application(posting_id=posting.id, channel=CHANNEL_MANUAL, status="applied" if applied else "saved", applied_at=applied))
    posting = JobPosting(source="tsenta", company_name="Acme", title="Auto")
    db.session.add(posting)
    db.session.flush()
    db.session.add(Application(posting_id=posting.id, channel="auto", status="applied", applied_at=now))   # AutoApply's isn't yours
    db.session.add(ResumeVersion(run_id="run-1", status="done", finished_at=now))   # tailoring isn't a tile
    db.session.commit()

    html = client.get("/").get_data(as_text=True)
    assert "Today so far" in html
    assert '<span class="so-far-n">2</span><span class="so-far-label app-leadpursuit">leads messaged</span>' in html
    assert '<span class="so-far-n">2</span><span class="so-far-label app-dreamlist">applied in DreamList</span>' in html
    assert "resumes tailored" not in html and "resume tailored" not in html
    assert 'href="/dreamlist/?stage=applied"' in html


def test_today_so_far_starts_again_at_midnight_new_york():
    assert today.day_start_utc(_ny_to_utc(2026, 12, 2, 23, 59)) == _ny_to_utc(2026, 12, 2, 0)
    assert today.day_start_utc(_ny_to_utc(2026, 12, 3, 0, 1)) == _ny_to_utc(2026, 12, 3, 0)
    assert today.day_start_utc(_ny_to_utc(2026, 7, 1, 1)) == _ny_to_utc(2026, 7, 1, 0)   # summer time


def test_today_so_far_says_one_and_survives_a_failing_count(client, monkeypatch):
    from core.models import CHANNEL_MANUAL, Application, JobPosting
    posting = JobPosting(source="dreamlist", company_name="Acme", title="Role")
    db.session.add(posting)
    db.session.flush()
    db.session.add(Application(posting_id=posting.id, channel=CHANNEL_MANUAL, status="applied", applied_at=datetime.utcnow()))
    db.session.commit()

    def broken(since):
        raise RuntimeError("boom")
    monkeypatch.setattr(today, "DONE_TODAY", (("leadpursuit", "leads messaged", "lead messaged", broken),) + today.DONE_TODAY[1:])
    html = client.get("/").get_data(as_text=True)
    assert '1</span><span class="so-far-label app-dreamlist">applied in DreamList</span>' in html
    assert '<span class="so-far-n">–</span><span class="so-far-label app-leadpursuit">leads messaged</span>' in html


def test_a_lead_moved_to_contacted_counts_as_messaged(client):
    """#146: dragging a lead to Contacted counts, once per lead, with or without a logged message."""
    from apps.leadpursuit.models import ACT_OUTREACH
    dragged, logged, both = _lead("Dee Drag", "reach"), _lead("Lo Logged", "reach"), _lead("Bo Both", "reach")
    other, yesterday = _lead("Ot Other", "reach"), _lead("Yes Terday", "reach")
    dragged.set_stage("contacted")
    both.set_stage("contacted")
    both.activities.append(LeadActivity(kind=ACT_OUTREACH, happened_at=datetime.utcnow(), text="hi"))
    logged.log_contact(ACT_OUTREACH, datetime.utcnow(), "email", "hi")        # moves it to Contacted as well
    other.set_stage("replied")                                                 # not Contacted
    yesterday.set_stage("contacted", when=today.day_start_utc() - timedelta(minutes=1))
    db.session.commit()
    html = client.get("/").get_data(as_text=True)
    assert '<span class="so-far-n">3</span><span class="so-far-label app-leadpursuit">leads messaged</span>' in html


def test_a_dreamlist_card_dragged_to_applied_counts(client):
    """#146: the board's drag (JSON) to Applied counts in "applied in DreamList", like I applied."""
    client.post("/dreamlist/openings", data={"company": "Acme", "title": "Engineer", "url": "https://jobs.example/drag"})
    from core.models import Application
    card = Application.query.filter_by(channel="manual").one()
    assert client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "applied"},
                       headers={"X-Requested-With": "fetch", "Accept": "application/json"}).get_json()["ok"]   # as dreamlist.js drags
    html = client.get("/").get_data(as_text=True)
    assert '<span class="so-far-n">1</span><span class="so-far-label app-dreamlist">applied in DreamList</span>' in html
