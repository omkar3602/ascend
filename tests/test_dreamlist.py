"""DreamList's board (build plan red 2), with the apps it links to (suite-level, so it may use them all). Done when: a target-company opening
goes from Saved to Applied with its tailored resume attached, and its card
links to that company's contacts in LeadPursuit."""
from datetime import datetime, timedelta

import pytest

from app import create_app
from apps.autoapply.models import Job
from apps.dreamlist import board, today
from apps.dreamlist.models import ApplicationActivity
from apps.leadpursuit.models import Contact, SearchRun
from core import companies
from core.db import db
from core.models import Application, JobPosting, ResumeVersion
from tests.dbutil import fresh_url

JD = "Senior Software Engineer, Bot Detection. Build the systems that keep bots out. " * 3


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def _add(client, **form):
    data = {"company": "Hugging Face", "title": "Senior SWE, Bot Detection", "url": "https://apply.workable.com/huggingface/j/1",
            "location": "Remote", "description": JD, **form}
    return client.post("/dreamlist/openings", data=data)


def _card():
    return Application.query.filter_by(channel="manual").one()


def _lead_at(company_name, name="Denis Yarats"):
    company = companies.get_or_create(company_name)
    company.on_leads_board = True
    run = SearchRun(company_id=company.id, kind="manual", query_text="added by hand", status="completed")
    db.session.add(run)
    db.session.flush()
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key=f"name:{name.lower()}",
                      full_name=name, title="Co-Founder and CTO")
    db.session.add(contact)
    db.session.commit()
    return contact


def test_an_opening_becomes_a_card_under_saved(client):
    resp = _add(client)
    assert resp.status_code == 302
    card = _card()
    assert card.status == "saved" and card.posting.source == "dreamlist" and card.posting.description == JD.strip()
    assert card.posting.company.normalized_name == "hugging face" and not card.posting.company.on_leads_board
    assert [a.text for a in card.activities] == ["Saved"]
    _add(client)   # the same link again is the same card
    assert Application.query.count() == 1 and JobPosting.query.count() == 1
    page = client.get("/dreamlist/").get_data(as_text=True)
    assert "Hugging Face" in page and '<span class="dl-count">1</span>' in page and "Tailor resume" in page


def test_an_opening_needs_a_company_a_role_and_a_real_link(client):
    _add(client, company="")
    _add(client, url="not a link")
    assert Application.query.count() == 0


def test_saved_to_applied_with_the_tailored_resume_and_the_companys_contacts(client, app, monkeypatch):
    """The done-when, end to end."""
    from types import SimpleNamespace

    from apps.tailorkit.services import library
    monkeypatch.setattr(library, "current", lambda: SimpleNamespace(label="Software Engineer"))   # a base resume
    monkeypatch.setattr(library, "project_names", lambda base: None)
    contact = _lead_at("Hugging Face")
    _add(client)
    card = _card()

    # 1. Tailor resume: the card moves to Tailoring and TailorKit opens with the job filled in.
    resp = client.post(f"/dreamlist/cards/{card.id}/tailor")
    assert resp.headers["Location"] == f"/tailorkit/resume/?posting={card.posting_id}"
    assert _card().status == "tailoring"
    form = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert f'name="posting_id" value="{card.posting_id}"' in form and "Build the systems that keep bots out." in form
    # TailorKit's run for that posting (made by TailorKit's worker in the service).
    db.session.add(ResumeVersion(run_id="20261127-090000-abcd", posting_id=card.posting_id, company_id=card.posting.company_id,
                                 company_name="Hugging Face", role="Senior SWE, Bot Detection", status="done"))
    db.session.commit()
    assert "Resume ready" in client.get("/dreamlist/").get_data(as_text=True)

    # 2. I applied: Applied, dated, with that resume attached.
    client.post(f"/dreamlist/cards/{card.id}/applied")
    card = _card()
    assert card.status == "applied" and card.applied_at is not None
    assert card.resume_version.run_id == "20261127-090000-abcd"
    assert "Tailoring → Applied (tailored resume attached)" in [a.text for a in card.activities]

    # 3. The card links to the company's contacts in LeadPursuit, and you can mark the referral.
    page = client.get(f"/dreamlist/cards/{card.id}").get_data(as_text=True)
    assert f'href="/leadpursuit/companies/{card.posting.company_id}?back=' in page
    assert f'href="/leadpursuit/{contact.id}?back=' in page and "Denis Yarats" in page
    assert 'href="/tailorkit/resume/jobs/20261127-090000-abcd?back=' in page and "sent with the application" in page
    client.post(f"/dreamlist/cards/{card.id}/referral", data={"contact_id": contact.id})
    assert _card().referral_name == "Denis Yarats"
    client.post(f"/dreamlist/cards/{card.id}/referral", data={"contact_id": 999})   # not a lead there: cleared
    assert _card().referral_name is None

    # And LeadPursuit's company page lists it as sent by you, linked to the card.
    company_page = client.get(f"/leadpursuit/companies/{card.posting.company_id}").get_data(as_text=True)
    applications = company_page.split('id="applications"')[1].split("</section>")[0]
    assert "DreamList" in applications and f'href="/dreamlist/cards/{card.id}?back=' in applications


def test_tailorkit_ties_the_run_to_the_posting(client, app, monkeypatch):
    from apps.tailorkit.services import jobs, library, llm
    _add(client)
    card = _card()
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(library, "current", lambda: object())
    monkeypatch.setattr(library, "project_names", lambda base: None)
    made = []
    monkeypatch.setattr(jobs, "create", lambda *a, **kw: made.append(kw) or "20261127-100000-beef")
    client.post("/tailorkit/resume/jobs", data={"job_description": JD, "posting_id": card.posting_id})
    client.post("/tailorkit/resume/jobs", data={"job_description": JD, "posting_id": 99999})
    assert [m["posting_id"] for m in made] == [card.posting_id, None]


def test_every_move_is_logged_and_the_board_takes_drags(client):
    _add(client)
    card_id = _card().id
    for stage in ("applied", "assessment", "interviewing"):
        resp = client.post(f"/dreamlist/cards/{card_id}/stage", data={"stage": stage}, headers={"X-Requested-With": "fetch"})
        assert resp.get_json() == {"ok": True, "stage": stage}
    assert client.post(f"/dreamlist/cards/{card_id}/stage", data={"stage": "hired"}, headers={"X-Requested-With": "fetch"}).status_code == 400
    texts = [a.text for a in ApplicationActivity.query.order_by(ApplicationActivity.id)]
    assert texts == ["Saved", "Saved → Applied", "Applied → Assessment", "Assessment → Interviewing"]
    assert _card().applied_at is not None   # dated even when dragged straight to Applied


def test_a_nudge_after_fourteen_quiet_days(client, app):
    _add(client)
    card = _card()
    board.move(card, "applied")
    db.session.commit()
    assert not board.nudge_due(card)
    card.status_changed_at = datetime.utcnow() - timedelta(days=15)
    db.session.commit()
    assert board.nudge_due(card)
    with app.test_request_context():
        assert today.summary() == {"built": True, "to_apply": 0, "applied": 1, "nudges": 1, "url": "/dreamlist/"}
    assert "worth a nudge" in client.get(f"/dreamlist/cards/{card.id}").get_data(as_text=True)


def test_autoapply_never_sees_dreamlists_cards(client):
    _add(client)
    assert Job.query.count() == 0


def test_notes_and_removing_a_card(client):
    _add(client)
    card_id = _card().id
    client.post(f"/dreamlist/cards/{card_id}/note", data={"text": "Recruiter call Friday"})
    assert "Recruiter call Friday" in client.get(f"/dreamlist/cards/{card_id}").get_data(as_text=True)
    client.post(f"/dreamlist/cards/{card_id}/delete")
    assert Application.query.count() == 0 and JobPosting.query.count() == 0 and ApplicationActivity.query.count() == 0
    assert client.get(f"/dreamlist/cards/{card_id}").status_code == 404


def test_five_lanes_hold_the_seven_stages(client):
    """#98: fewer columns, after LeadPursuit's board. The stages (and the data) don't change, so no migration."""
    from apps.dreamlist.models import LANES, STAGES
    assert [label for _, label, _, _ in LANES] == ["To apply", "Applied", "Interviewing", "Offer", "Closed"]
    assert [s for *_, stages in LANES for s in stages] == [key for key, _ in STAGES]      # every stage, in order, in one lane
    _add(client)
    card = _card()
    for stage, lane in (("tailoring", "to-apply"), ("applied", "applied"), ("assessment", "interviewing"), ("interviewing", "interviewing"),
                        ("offer", "offer"), ("closed", "closed"), ("saved", "to-apply")):
        client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": stage})
        html = client.get(f"/dreamlist/?stage={stage}").get_data(as_text=True)
        section = html[html.index(f'id="lane-{lane}"'):].split("</section>")[0]
        assert f'data-card-id="{card.id}"' in section and f'<option value="{stage}" selected>' in section, stage
        assert f'data-current="lane-{lane}"' in html                                       # the phone starts at that lane
        assert html.count('class="dl-col ') == 5
    assert board.lane_of("nonsense") == "to-apply"


def test_the_navbar_and_the_target_list_note(client):
    """#98: the suite's navbar with two tabs; the target-list note is behind an "i" and on the Target companies page."""
    note = "AutoApply skips every company on your target list, so everything on this board was sent by you."
    for path, active in (("/dreamlist/", "Board"), ("/dreamlist/targets", "Board"), ("/dreamlist/import", "Import openings")):
        html = client.get(path).get_data(as_text=True)
        tabs = html[html.index('<nav class="tabs">'):].split("</nav>")[0]
        assert tabs.count("<a ") == 2 and f'active" href="{"/dreamlist/import" if active != "Board" else "/dreamlist/"}">{active}<' in tabs, path
    html = client.get("/dreamlist/").get_data(as_text=True)
    info = html[html.index('class="dl-info"'):].split("</details>")[0]
    assert note in info and html.count(note) == 1 and "dl-banner" not in html
    head = html[html.index('class="dl-head-actions"'):]
    assert head.index("Target companies") < head.index("dl-info") < head.index("Add an opening")
    assert note in client.get("/dreamlist/targets").get_data(as_text=True)


def test_the_board_has_no_scrollbar_and_its_columns_share_the_width(client):
    css = client.get("/dreamlist/static/dreamlist.css").get_data(as_text=True)
    board = css[css.index(".dl-board {"):css.index("}", css.index(".dl-board {"))]
    assert "scrollbar-width: none" in board and "overflow-x: auto" in board
    assert "1fr)" in board
    assert ".dl-board::-webkit-scrollbar { display: none; }" in css
