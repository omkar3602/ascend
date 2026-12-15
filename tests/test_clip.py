"""Red 1c (#39), done when: the extension shows a posting's role, company, link and description to check and
edit, nothing is saved until Save, and a second Save, or Duet listing the same link, adds nothing."""
import json
import pathlib

import pytest

from app import create_app
from apps.dreamlist import board, discover, imports, page_reader
from apps.dreamlist.models import DiscoveredOpening
from core import companies, job_feeds
from core.db import db
from core.models import Application, Company, JobPosting, ResumeVersion
from tests.dbutil import fresh_url
from tests.test_job_reader import JOB, MAIN, NOT_JOBS, PAGE

EXTENSION = {"Origin": "chrome-extension://abcdef"}
ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = "https://careers.stripe.com/jobs/7654321?utm_source=linkedin"


@pytest.fixture(autouse=True)
def no_feeds(monkeypatch):
    """No network: every feed is off unless a test turns one on."""
    def fetch(url, html=""):
        raise job_feeds.FeedError("no feed for this site")
    monkeypatch.setattr(job_feeds, "fetch", fetch)


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        for name, careers in (("Stripe", "https://stripe.com/jobs/search"), ("Google", "https://www.google.com/about/careers/applications/jobs/results"),
                              ("NVIDIA", "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"), ("Microsoft", "https://careers.microsoft.com/v2/global/en/home.html"),
                              ("Amazon", "https://www.amazon.jobs/en/"), ("Capital One", "https://www.capitalonecareers.com/")):
            imports.add_target(name, careers)
        db.session.commit()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def page(url=URL, **kw):
    return {"url": url, "title": "Backend Engineer - Stripe", "og_title": "Backend Engineer - Stripe", "site_name": "", "headings": ["Backend Engineer"],
            "ld": [], "selected": "", "main_text": MAIN, "html": PAGE, **kw}


def read(client, body=None):
    return client.post("/dreamlist/clip/read", json=body if body is not None else page(), headers=EXTENSION).get_json()


def save(client, form):
    return client.post("/dreamlist/clip/save", json=form, headers=EXTENSION)


def clip(client, body=None, **edits):
    """Open the popup on a page, edit what it read, press Save."""
    got = read(client, body)
    return save(client, {**got["opening"], "card": got["card"] and got["card"]["id"], **edits}).get_json()


def cards():
    return Application.query.filter_by(channel="manual").all()


def test_opening_it_saves_nothing(client):
    assert duet().added
    before = (JobPosting.query.count(), Company.query.count())
    got = read(client)
    assert got["opening"]["title"] == "Backend Engineer" and got["source"] == "page" and got["card"] is None and got["waiting"] and not got["why"]
    assert got["opening"]["location"] == "New York, NY"      # from Discover: the page had none
    read(client, page("https://careers.newco.example/jobs/1234567", title="Backend Engineer", og_title="", ld=[ld(hiringOrganization={"name": "Newco"})]))
    assert not cards() and (JobPosting.query.count(), Company.query.count()) == before and discover.pending_count() == 1
    for path in ("", "/"):      # what saved on a click before: an old popup can't
        assert client.post(f"/dreamlist/clip{path}", json=page(), headers=EXTENSION).status_code in (404, 405)


def test_save_keeps_what_you_changed(client):
    reply = clip(client, company="Initech", title="Backend Engineer II", location="Remote", posted_at="2026-11-25", description="My own words.\n- one",
                 url="https://initech.example/jobs/9?utm_source=x")
    assert reply["status"] == "saved" and reply["off_target"]
    posting = cards()[0].posting
    assert (posting.company_name, posting.title, posting.location, str(posting.posted_at)[:10], posting.description, posting.url) == (
        "Initech", "Backend Engineer II", "Remote", "2026-11-25", "My own words.\n- one", "https://initech.example/jobs/9")


def test_save_changes_on_a_card_already_there(client):
    first = clip(client)
    got = read(client)
    assert got["card"]["id"] == first["card"]["id"] and got["card"]["stage"] == "To apply" and not got["why"]
    posting = cards()[0].posting
    posting.url, posting.description = posting.url + "?utm_source=x", posting.description.replace("\n", "  \n")
    db.session.commit()
    assert clip(client)["filled"] == []      # spacing and tracking aren't changes
    reply = clip(client, title="Backend Engineer, Payments", location="Seattle, WA", company="Initech")
    assert reply["status"] == "changed" and reply["filled"] == ["company", "title", "location"] and reply["undo"] is None and len(cards()) == 1
    assert (posting.title, posting.location, posting.company.name) == ("Backend Engineer, Payments", "Seattle, WA", "Initech")
    assert clip(client, location="")["filled"] == ["location"] and posting.location is None
    assert read(client)["opening"]["title"] == "Backend Engineer, Payments"      # the card's own, not the page's


def test_changes_need_their_card_and_their_own_link(client):
    clip(client)
    form = {"company": "Stripe", "title": "SWE", "url": "https://careers.stripe.com/jobs/1111111"}
    other = save(client, form).get_json()["card"]["id"]
    assert save(client, {**form, "url": URL, "card": other}).status_code == 409
    assert save(client, {**form, "card": 999}).status_code == 404 and save(client, {**form, "card": "x"}).status_code == 404
    assert len(cards()) == 2


def test_saving_under_a_link_that_has_a_card_adds_and_overwrites_nothing(client):
    clip(client)
    reply = save(client, {"company": "Initech", "title": "Other", "url": URL}).get_json()
    assert reply["status"] == "already" and cards()[0].posting.title == "Backend Engineer" and len(cards()) == 1


def test_save_puts_the_posting_on_the_board(client):
    reply = clip(client)
    card, = cards()
    assert reply["status"] == "saved" and reply["card"]["id"] == card.id and not reply["off_target"] and reply["undo"]
    assert (card.posting.title, card.posting.company_name, card.posting.url) == ("Backend Engineer", "Stripe", "https://careers.stripe.com/jobs/7654321")
    assert card.status == "saved" and "2+ years of experience" in card.posting.description and "First Name" not in card.posting.description
    assert reply["card"]["description"] == len(card.posting.description)
    assert b"Backend Engineer" in client.get("/dreamlist/").data


def test_a_second_click_or_duet_adds_nothing(client):
    clip(client)
    again = clip(client, page("https://www.careers.stripe.com/jobs/7654321/?gh_src=x#apply"))
    assert again["status"] == "changed" and again["filled"] == [] and again["undo"] is None and len(cards()) == 1
    report = imports.import_openings("d.csv", b'company,role,location,link\nStripe,Software Engineer,"New York, NY",https://careers.stripe.com/jobs/7654321?ref=duet\n')
    assert report.already and report.added == [] and len(cards()) == 1 and discover.pending_count() == 0


def duet(link=b"https://careers.stripe.com/jobs/7654321?ref=duet", title=b"Software Engineer II"):
    report = imports.import_openings("d.csv", b'company,role,location,link\nStripe,' + title + b',"New York, NY",' + link + b'\n')
    db.session.commit()
    return report


def test_clicking_on_an_opening_waiting_in_discover_keeps_it(client):
    assert duet().added and discover.pending_count() == 1
    reply = clip(client)
    row = DiscoveredOpening.query.one()
    assert reply["status"] == "saved" and row.status == "kept" and row.application_id == reply["card"]["id"]
    assert discover.pending_count() == 0 and cards()[0].posting.location == "New York, NY" and "2+ years" in cards()[0].posting.description
    assert duet(b"https://careers.stripe.com/jobs/7654321?utm_source=z").already and discover.pending_count() == 0
    assert client.post("/dreamlist/clip/undo", json={"undo": reply["undo"]}, headers=EXTENSION).get_json()["ok"]
    assert not cards() and row.status == "pending" and row.application_id is None and discover.pending_count() == 1


def test_discover_lists_one_opening_once_however_its_link_is_written(client):
    assert duet().added and duet(b"https://www.careers.stripe.com/jobs/7654321/").already
    assert DiscoveredOpening.query.count() == 1


def test_a_dismissed_opening_you_click_on_is_saved_and_undo_dismisses_it_again(client):
    duet()
    row = DiscoveredOpening.query.one()
    discover.dismiss(row)
    db.session.commit()
    undo = clip(client)["undo"]
    assert len(cards()) == 1 and row.status == "kept"
    client.post("/dreamlist/clip/undo", json={"undo": undo}, headers=EXTENSION)
    assert not cards() and row.status == "dismissed"


def test_leadpursuit_sees_the_card_however_the_link_is_written(client):
    clip(client)
    stripe = companies.find("Stripe").id
    assert board.finder([stripe])(stripe, "x", "https://careers.stripe.com/jobs/7654321?gh_src=1").id == cards()[0].id
    assert board.finder([stripe])(stripe, "Backend Engineer", "https://careers.stripe.com/jobs/9999999") is None


def test_clicking_on_a_card_from_duet_fills_in_its_blanks_and_nothing_else(client):
    duet()
    discover.keep(DiscoveredOpening.query.one())
    db.session.commit()
    card, = cards()
    board.mark_applied(card)
    db.session.commit()
    reply = clip(client)
    assert reply["status"] == "changed" and reply["filled"] == ["description"] and reply["card"]["stage"] == "Applied"
    assert card.posting.title == "Software Engineer II" and card.posting.location == "New York, NY" and "2+ years" in card.posting.description
    assert clip(client)["filled"] == []


def test_the_feeds_text_and_place_come_first(client, monkeypatch):
    monkeypatch.setattr(job_feeds, "fetch", lambda url, html="": job_feeds.Posting("Lever", "Platform Engineer", "Seattle, WA", "2026-11-20T10:00:00Z", JOB))
    body = page("https://jobs.lever.co/acme-labs/1234/apply", title="Acme - Apply", headings=[], main_text="")
    assert read(client, body)["source"] == "Lever feed" and clip(client, body)["off_target"]
    posting = cards()[0].posting
    assert (posting.title, posting.company_name, posting.location, str(posting.posted_at)[:10], posting.url) == (
        "Platform Engineer", "Acme Labs", "Seattle, WA", "2026-11-20", "https://jobs.lever.co/acme-labs/1234")


def test_text_you_selected_is_the_description(client):
    body = page(selected="My own selection of this job. " * 10)
    assert read(client, body)["source"] == "what you selected" and clip(client, body)["status"] == "saved" and cards()[0].posting.description.startswith("My own selection")


def test_a_stray_selection_is_not(client):
    clip(client, page(selected="Backend"))
    assert "2+ years" in cards()[0].posting.description


def ld(**kw):
    return json.dumps({"@context": "https://schema.org", "@graph": [{"@type": "JobPosting", "title": "Backend Engineer", "datePosted": "2026-11-19T11:08:48-08:00",
                       "hiringOrganization": {"@type": "Organization", "name": "Initech"}, "jobLocation": [{"address": {"addressLocality": "Austin", "addressRegion": "TX"}}],
                       "description": "cut off", **kw}]})


def test_job_posting_data_gives_the_company_place_and_date_but_not_the_description(client):
    clip(client, page("https://initech.example/jobs/backend-engineer", title="Backend Engineer", og_title="", ld=["not json", ld()]))
    posting = cards()[0].posting
    assert (posting.company_name, posting.location, str(posting.posted_at)[:10]) == ("Initech", "Austin, TX", "2026-11-19")
    assert "2+ years" in posting.description


def test_the_last_jobs_data_left_behind_is_not_used(client):
    clip(client, page(ld=[ld(title="Accountant")]))
    posting = cards()[0].posting
    assert posting.title == "Backend Engineer" and posting.location is None


@pytest.mark.parametrize("body", [
    page("https://stripe.com/jobs/search?q=engineer", title="Jobs at Stripe", og_title="Stripe Jobs", headings=["Jobs"]),                  # a list
    page(main_text=NOT_JOBS["a Lever application form"], html=""),                                                                         # a form
    page(main_text=NOT_JOBS["a closed iCIMS posting, then the other jobs"], html=""),                                                      # closed
    page("https://en.wikipedia.org/wiki/Job", title="Job - Wikipedia", og_title="", headings=["Job"], main_text="Job is a book. " * 90, html=""),
    page(title="", og_title="", headings=[]),                                                                                              # no role
    page("https://careers.unknown.example/jobs/7654321", title="Backend Engineer", og_title=""),                                           # no company
])
def test_anything_unsure_says_why(client, body):
    assert read(client, body)["why"] and not cards()


def test_the_sites_name_without_its_careers_words(client):
    clip(client, page("https://explore.jobs.netflix.example/careers/job/790312345", title="Backend Engineer", og_title="", site_name="Careers at Netflix"))
    assert cards()[0].posting.company_name == "Netflix"


def test_a_job_site_that_does_not_say_whose_it_is_asks(client):
    body = page("https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/job/210701234", title="Backend Engineer", og_title="Backend Engineer", site_name="JPMC Candidate Experience page")
    assert read(client, body)["opening"]["company"] == "" and clip(client, body)["ok"] is False
    companies.get_or_create("JPMC")
    db.session.commit()
    assert clip(client, body)["card"]["company"] == "JPMC"


def test_pages_chrome_will_not_let_it_read(client):
    for url in ("chrome://extensions", "", "file:///x.pdf", "https://[bad"):
        assert read(client, {"url": url})["why"] and save(client, {"url": url, "company": "A", "title": "B"}).status_code == 400
    assert read(client, {"url": "https://x.example/a.pdf"})["why"]
    assert read(client, {"url": ["x"], "ld": "x", "headings": [1, {}], "html": {}})["why"]
    assert not cards()


def test_nothing_is_read_on_linkedin(client):
    reply = read(client, page("https://www.linkedin.com/jobs/view/4479031834"))
    assert "LinkedIn" in reply["why"][0]
    assert reply["opening"]["title"] == reply["opening"]["company"] == reply["opening"]["description"] == ""
    popup = (ROOT / "extensions/ascend/dreamlist.js").read_text()
    assert popup.index("linkedin") < popup.index("executeScript({")        # the extension's DreamList tab doesn't look either


def test_a_form_needs_a_company_and_a_role(client):
    form = {"url": "https://www.linkedin.com/jobs/view/1", "company": " Initech ", "title": "SWE", "location": "", "description": "short", "posted_at": "soon"}
    for gap in ({"company": ""}, {"company": "!!!"}, {"title": " "}):
        bad = save(client, {**form, **gap})
        assert bad.status_code == 400 and bad.get_json()["message"] and not cards()
    assert save(client, form).get_json()["status"] == "saved"
    posting = cards()[0].posting
    assert (posting.company_name, posting.title, posting.description, posting.posted_at) == ("Initech", "SWE", "short", None)


def test_undo_removes_only_a_card_that_click_made_and_nothing_touched(client):
    undo = clip(client)["undo"]
    assert client.post("/dreamlist/clip/undo", json={"undo": undo}, headers=EXTENSION).get_json()["ok"]
    assert not cards() and JobPosting.query.count() == 0
    assert client.post("/dreamlist/clip/undo", json={"undo": undo}, headers=EXTENSION).get_json()["ok"]      # twice is fine
    undo = clip(client)["undo"]
    board.move(cards()[0], "applied")
    db.session.commit()
    assert client.post("/dreamlist/clip/undo", json={"undo": undo}, headers=EXTENSION).status_code == 409 and len(cards()) == 1
    for bad in ("", "1", str(cards()[0].id), None):
        assert client.post("/dreamlist/clip/undo", json={"undo": bad}, headers=EXTENSION).status_code == 400
    assert len(cards()) == 1


def test_undo_leaves_a_card_with_a_tailored_resume(client):
    undo = clip(client)["undo"]
    db.session.add(ResumeVersion(run_id="r", posting_id=cards()[0].posting_id, status="queued"))
    db.session.commit()
    assert client.post("/dreamlist/clip/undo", json={"undo": undo}, headers=EXTENSION).status_code == 409


def test_a_company_off_the_list_is_saved_and_can_be_added(client):
    reply = clip(client, page("https://initech.example/jobs/backend-engineer", title="Backend Engineer", og_title="", ld=[ld()]))
    assert reply["status"] == "saved" and reply["off_target"] and not companies.find("Initech").is_target
    added = client.post("/dreamlist/clip/target", json={"card": reply["card"]["id"]}, headers=EXTENSION).get_json()
    assert added == {"ok": True, "company": "Initech"} and companies.find("Initech").is_target
    assert client.post("/dreamlist/clip/target", json={"card": "x"}, headers=EXTENSION).status_code == 404


@pytest.mark.parametrize("path", ["/read", "/save", "/undo", "/target"])
@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:8000"}])
def test_no_website_can_use_it(client, path, headers):
    assert client.post(f"/dreamlist/clip{path}", json=page(), headers=headers or {"X": "1"}).status_code == 403
    assert client.post(f"/dreamlist/clip{path}", data={"url": URL}, headers=EXTENSION).status_code == 403       # nor as a form
    assert "Access-Control-Allow-Origin" not in client.post(f"/dreamlist/clip{path}", json=page(), headers=EXTENSION).headers


def test_the_addresses_are_json_with_no_get(client):
    assert client.get("/dreamlist/clip/save").status_code in (403, 405)


@pytest.mark.parametrize("url, company", [
    ("https://careers.stripe.com/x/1", "Stripe"), ("https://stripe.com/careers/listing/x/1", "Stripe"),
    ("https://www.google.com/about/careers/applications/jobs/results/1-x", "Google"), ("https://www.google.com/search?q=jobs", None),
    ("https://docs.google.com/document/d/1", None), ("https://apply.careers.microsoft.com/careers/job/1", "Microsoft"),
    ("https://nvidia.wd5.myworkdayjobs.com/en-US/Other/job/x", "NVIDIA"), ("https://acme.wd5.myworkdayjobs.com/x/job/y", None),
    ("https://amazon.jobs/en/jobs/1/x", "Amazon"), ("https://boards.greenhouse.io/stripe/jobs/1", "Stripe"), ("https://boards.greenhouse.io/acme/jobs/1", None),
    ("https://jobs.ashbyhq.com/capital-one/1", "Capital One"), ("https://notstripe.com/jobs/1", None),
])
def test_which_target_a_link_belongs_to(app, url, company):
    found = page_reader._target(url)
    assert (found.name if found else None) == company


@pytest.mark.parametrize("title, og, headings, role", [
    ("Software Engineer II, Early Career — Google Careers", "Software Engineer II, Early Career", ["Job Details"], "Software Engineer II, Early Career"),
    ("Software Engineer II | Microsoft Careers", "Software Engineer II | Microsoft Careers", ["Single Position", "Software Engineer II"], "Software Engineer II"),
    ("US - Specialist - Jobs - Careers at Apple", "US - Specialist - Jobs - Careers at Apple", ["US - Specialist"], "US - Specialist"),
    ("Staff Engineer, App Runtime | Engineering | Snowflake", "", ["STAFF ENGINEER, APP RUNTIME", "About us"], "Staff Engineer, App Runtime"),
    ("Job Application for Fellows Program at Anthropic", "Fellows Program", ["Fellows Program", "About"], "Fellows Program"),
    ("Data Engineer - Acme", "", [], "Data Engineer"),
    ("Careers at Netflix", "Careers at Netflix", ["Careers at Netflix"], ""),
])
def test_the_role_as_the_page_shows_it(title, og, headings, role):
    shown = " ".join([*headings, role]) if role else "Welcome to our jobs"
    assert page_reader._title({"title": title, "og_title": og, "headings": headings, "main_text": shown, "site_name": ""}, None) == role


@pytest.mark.parametrize("a, b, same", [
    ("https://www.amazon.jobs/en/jobs/10568469/x", "https://amazon.jobs/en/jobs/10568469/x?utm_source=1", True),
    ("https://jobs.lever.co/acme/1/apply", "https://jobs.lever.co/acme/1", True),
    ("https://g.example/jobs/123456789-swe?q=a&location=b", "https://g.example/jobs/123456789-swe", True),
    ("https://stripe.com/jobs/search?gh_jid=1", "https://stripe.com/jobs/search?gh_jid=2", False),
    ("https://stripe.com/jobs/search?gh_jid=1&gh_src=z", "https://stripe.com/jobs/search?gh_jid=1", True),
    ("https://a.wd1.myworkdayjobs.com/en-US/S/job/x/R1", "https://a.wd1.myworkdayjobs.com/S/job/x/R1", True),
    ("https://x.example/app#/job/1", "https://x.example/app#/job/2", False),
    ("https://x.example/jobs/a", "https://x.example/jobs/b", False),
])
def test_links_that_are_the_same_posting(a, b, same):
    assert (board.link_key(a) == board.link_key(b)) is same


def test_the_extension_asks_for_no_more_than_it_needs():
    # One Ascend extension since #167: DreamList's tab plus LinkedIn tracking (tests/test_leadpursuit_extension.py).
    manifest = json.loads((ROOT / "extensions/ascend/manifest.json").read_text())
    assert manifest["permissions"] == ["activeTab", "scripting", "storage", "alarms"] and manifest["host_permissions"] == ["http://127.0.0.1/*"]
    assert [s["matches"] for s in manifest["content_scripts"]] == [["https://www.linkedin.com/*"]]   # only LinkedIn's tracking reads a page by itself
    for icon in manifest["icons"].values():
        assert (ROOT / "extensions/ascend" / icon).exists()
    popup = (ROOT / "extensions/ascend/dreamlist.js").read_text()
    assert "innerHTML" not in popup and "input, textarea, select" in popup      # page text is never markup; form fields never leave the page


def test_a_renamed_company_shows_its_current_name_and_is_the_one_added(client):
    """#139: the extension shows the company's current name, and saving it unchanged doesn't put the old one back."""
    clip(client, page("https://initech.example/jobs/backend-engineer", title="Backend Engineer", og_title="", ld=[ld()]))
    company = companies.find("Initech")
    client.post(f"/leadpursuit/companies/{company.id}/edit", data={"name": "Newname"})
    db.session.expire_all()
    body = page("https://initech.example/jobs/backend-engineer", title="Backend Engineer", og_title="", ld=[ld()])
    got = read(client, body)
    assert got["opening"]["company"] == got["card"]["company"] == "Newname"
    reply = clip(client, body)
    assert reply["filled"] == [] and reply["card"]["company"] == "Newname"
    added = client.post("/dreamlist/clip/target", json={"card": reply["card"]["id"]}, headers=EXTENSION).get_json()
    assert added == {"ok": True, "company": "Newname"} and db.session.get(Company, company.id).is_target and companies.find("Initech") is None
