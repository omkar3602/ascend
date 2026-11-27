"""TailorKit's Reachout tab (build plan red 3), with LeadPursuit's lead
details and logging (suite-level, so it may use both apps). The prompt itself,
prompts/reachout.md, comes from Omkar's Instagram prompt; these tests use a
stand-in prompt and a fake model."""
import json
import os
import shutil

import pytest

from app import create_app
from apps.leadpursuit.models import ACT_OUTREACH, Contact, SearchRun
from apps.tailorkit import config as tk_config
from apps.tailorkit.services import library, llm, reachout
from apps.tailorkit.services.schema import ReachoutDraft
from core import companies
from core.db import db
from tests.dbutil import fresh_url

JD = "DevOps Engineer at Versana. Build and run AWS infrastructure and data pipelines. " * 3
BASE = {"name": "Jane Doe", "contact": [{"text": "linkedin.com/in/janedoe", "url": "https://linkedin.com/in/janedoe"}],
        "skills": [{"category": "Cloud", "items": "AWS"}],
        "experience": [{"title": "Engineer", "company": "SculptSoft", "bullets": ["Built AWS data pipelines"]}]}


@pytest.fixture
def app(tmp_path, monkeypatch):
    from apps.leadpursuit.services import startup_search
    monkeypatch.setattr(startup_search, "_load", lambda: [])
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def prompt(tmp_path, monkeypatch):
    """A stand-in prompt file and a fake model that records what it was asked."""
    path = tmp_path / "reachout.md"
    path.write_text("Write one short message. Use only facts from the BASE RESUME.")
    monkeypatch.setattr(reachout, "prompt_path", lambda: str(path))
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(library, "current", lambda: object())
    monkeypatch.setattr(library, "structured", lambda entry: BASE)
    asked = []

    def fake(system, user, schema, max_tokens=0, temperature=0):
        asked.append((system, user))
        assert schema is ReachoutDraft
        return ReachoutDraft(subject="ignored for LinkedIn", body="Hi David, I built AWS data pipelines at SculptSoft. Open to a chat?",
                             facts_used=["AWS pipelines, SculptSoft"])

    monkeypatch.setattr(llm, "complete_json", fake)
    return asked


@pytest.fixture
def lead(app):
    company = companies.get_or_create("Versana")
    company.on_leads_board = True
    run = SearchRun(company_id=company.id, kind="manual", query_text="added by hand", status="completed")
    db.session.add(run)
    db.session.flush()
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="name:david kamp",
                      full_name="David Kamp", first_name="David", last_name="Kamp", title="CTO")
    db.session.add(contact)
    db.session.commit()
    return contact


@pytest.fixture(autouse=True)
def leave_no_drafts():
    os.makedirs(tk_config.OUTPUTS_DIR, exist_ok=True)
    before = set(os.listdir(tk_config.OUTPUTS_DIR))
    yield
    for name in set(os.listdir(tk_config.OUTPUTS_DIR)) - before:
        shutil.rmtree(os.path.join(tk_config.OUTPUTS_DIR, name), ignore_errors=True)


def test_tailorkit_has_resume_and_reachout_tabs(client):
    html = client.get("/tailorkit/reachout/").get_data(as_text=True)
    assert ">Resume</a>" in html and ">Reachout</a>" in html and "Write a reachout" in html


def test_without_the_prompt_nothing_is_written(client, lead, monkeypatch, tmp_path):
    monkeypatch.setattr(reachout, "prompt_path", lambda: str(tmp_path / "missing.md"))
    html = client.get(f"/tailorkit/reachout/?lead={lead.id}").get_data(as_text=True)
    assert "The Reachout prompt isn't here yet" in html
    resp = client.post("/tailorkit/reachout/", data={"lead": lead.id, "job_description": JD, "channel": "linkedin", "tone": "direct"})
    assert resp.status_code == 400 and "Add the Reachout prompt first" in resp.get_data(as_text=True)


def test_a_linkedin_note_for_a_lead_then_logged_in_leadpursuit(client, lead, prompt):
    page = client.get(f"/leadpursuit/{lead.id}").get_data(as_text=True)
    assert f'href="/tailorkit/reachout/?lead={lead.id}"' in page   # LeadPursuit's Write reachout
    form = client.get(f"/tailorkit/reachout/?lead={lead.id}").get_data(as_text=True)
    assert "To, filled in from LeadPursuit" in form and "David Kamp" in form and "CTO" in form
    resp = client.post("/tailorkit/reachout/", data={"lead": lead.id, "job_description": JD, "channel": "linkedin", "tone": "direct"})
    assert resp.status_code == 302
    (system, user), = prompt
    assert system.startswith("Write one short message") and "David Kamp, CTO, at Versana" in user
    assert "LinkedIn connection note: at most 300 characters" in user and "SculptSoft" in user and JD.strip()[:40] in user
    draft_page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Hi David, I built AWS data pipelines at SculptSoft." in draft_page
    assert "AWS pipelines, SculptSoft" in draft_page and "prompt reachout.md @" in draft_page
    assert "ignored for LinkedIn" not in draft_page   # no subject on a LinkedIn note
    draft_id = resp.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    assert os.path.exists(os.path.join(tk_config.OUTPUTS_DIR, f"reachout-{draft_id}", f"reachout-{draft_id}.json"))

    client.post(f"/tailorkit/reachout/drafts/{draft_id}/log")
    contact = db.session.get(Contact, lead.id)
    assert contact.stage == "contacted" and contact.follow_up_on is not None
    (outreach,) = [a for a in contact.activities if a.kind == ACT_OUTREACH]
    assert outreach.channel == "linkedin" and "Hi David" in outreach.text and "prompt reachout.md @" in outreach.text
    assert "Logged in LeadPursuit" in client.get(f"/tailorkit/reachout/drafts/{draft_id}").get_data(as_text=True)


def test_a_drafts_facts_come_from_the_base_resume_never_the_tailored_one(client, lead, prompt):
    run_id = "20261127-120000-cafe"
    folder = os.path.join(tk_config.OUTPUTS_DIR, run_id)
    os.makedirs(folder)
    job = {"id": run_id, "created_at": "2026-11-27T12:00:00", "status": "done", "step": "Done", "role": "DevOps Engineer",
           "company": "Versana", "job_description": JD, "base_label": "Software Engineer", "parent_id": None,
           "changes": [], "notes": [], "error": None}
    with open(os.path.join(folder, "job.json"), "w") as fh:
        json.dump(job, fh)
    with open(os.path.join(folder, "base.json"), "w") as fh:
        json.dump({**BASE, "name": "Jane From The Run"}, fh)
    with open(os.path.join(folder, "resume.json"), "w") as fh:
        json.dump({**BASE, "skills": [{"category": "Cloud", "items": "Kubernetes, Terraform"}]}, fh)   # tailored
    resp = client.post("/tailorkit/reachout/", data={"lead": lead.id, "run": run_id, "channel": "email", "tone": "warm"})
    (_, user), = prompt
    assert "Jane From The Run" in user and "Terraform" not in user
    assert "linkedin.com/in/janedoe" in user   # the base resume's contact links, for the sign-off
    assert "An email: a short subject line" in user and "TONE: Warm" in user
    draft_id = resp.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    assert os.path.exists(os.path.join(folder, f"reachout-{draft_id}.json"))   # beside the run's resume
    assert "ignored for LinkedIn" in client.get(resp.headers["Location"]).get_data(as_text=True)   # an email keeps its subject


def test_a_pasted_job_for_someone_not_in_leadpursuit(client, prompt):
    resp = client.post("/tailorkit/reachout/", data={"job_description": JD, "name": "Sam Roe", "title": "Recruiter",
                                                     "company": "Initech", "channel": "linkedin", "tone": "formal"})
    assert resp.status_code == 302
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Sent it? Log in LeadPursuit" not in page and "You send it yourself" in page
    assert client.post("/tailorkit/reachout/", data={"job_description": "short", "name": "Sam", "channel": "linkedin",
                                                     "tone": "direct"}).status_code == 400
    assert client.post("/tailorkit/reachout/", data={"job_description": JD, "channel": "linkedin", "tone": "direct"}).status_code == 400


def test_the_tailoring_prompt_adds_no_skill_you_havent_used():
    with open(os.path.join(tk_config.PROMPTS_DIR, "tailor.md"), encoding="utf-8") as fh:
        text = fh.read()
    assert "Only list skills the candidate has actually used" in text
    assert "Add 80% of the required" not in text


def test_the_reachout_prompt_is_in_and_fits_this_tab():
    """prompts/reachout.md, from Omkar's cold-email prompt: the inputs it names are the
    ones generate() sends, it can't search the web, so it never asks for company news,
    and the one-bullet rule and the fixed redirect paragraph are kept."""
    assert reachout.has_prompt()
    with open(reachout.prompt_path(), encoding="utf-8") as fh:
        text = fh.read()
    for heading in ("RECIPIENT", "CHANNEL", "TONE", "JOB DESCRIPTION", "BASE RESUME"):
        assert heading in text
    assert "[PASTE RESUME]" not in text and "[FOUNDER NAME]" not in text and "Search for" not in text
    assert "Not two, not three. One." in text and "rather than go through the black box" in text
    assert "under 120 words" in text and "no news" in text
