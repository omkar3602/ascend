"""A company renamed in LeadPursuit (#139): DreamList and TailorKit show its current name, not the copy saved with the card."""
from datetime import date
from types import SimpleNamespace

import pytest

from app import create_app
from apps.dreamlist import discover
from apps.dreamlist.models import DiscoveredOpening
from apps.leadpursuit.services import dedupe
from apps.tailorkit.services import library
from core import companies
from core.db import db
from core.models import Application, Company, JobPosting
from tests.dbutil import fresh_url


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "current", lambda: SimpleNamespace(label="Software Engineer"))   # a base resume
    monkeypatch.setattr(library, "project_names", lambda base: None)
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def _card(client):
    client.post("/dreamlist/openings", data={"company": "Oldname", "title": "Engineer", "url": "https://jobs.example/1"})
    client.get("/dreamlist/")   # shows, and so clears, "Saved Engineer at Oldname."
    return Application.query.filter_by(channel="manual").one()


def _rename(client, company_id, name):
    client.post(f"/leadpursuit/companies/{company_id}/edit", data={"name": name})
    assert db.session.get(Company, company_id).name == name
    db.session.remove()


def _pages(client, card):
    return [client.get(url).get_data(as_text=True) for url in
            ("/dreamlist/?stage=saved", f"/dreamlist/cards/{card.id}", f"/tailorkit/resume/?posting={card.posting_id}")]


def test_a_renamed_company_shows_its_new_name(client):
    card = _card(client)
    _rename(client, card.posting.company_id, "Newname")
    card = Application.query.one()
    for page in _pages(client, card):
        assert "Newname" in page and "Oldname" not in page
    client.post(f"/dreamlist/cards/{card.id}/applied")
    assert "Applied to Engineer at Newname." in client.get("/dreamlist/").get_data(as_text=True)
    # The copy stays as the source spelled it.
    assert Application.query.one().posting.company_name == "Oldname"


def test_a_merged_company_shows_the_one_it_was_merged_into(client):
    card = _card(client)
    into = companies.get_or_create("Newname")
    db.session.commit()
    dedupe.merge_companies(card.posting.company_id, into.id)
    db.session.commit()
    db.session.remove()
    for page in _pages(client, Application.query.one()):
        assert "Newname" in page and "Oldname" not in page


def test_a_kept_opening_shows_its_companys_new_name_in_discover(client):
    discover.add("Oldname", "Engineer", "", "https://jobs.example/1", None, date.today())
    db.session.commit()
    opening = DiscoveredOpening.query.one()
    client.post("/dreamlist/discover/decide", data={"day": opening.day.isoformat(), "action": f"keep:{opening.id}"})
    _rename(client, Application.query.one().posting.company_id, "Newname")
    page = client.get("/dreamlist/discover").get_data(as_text=True)
    assert '<td class="dv-co">Newname</td>' in page


def test_a_posting_without_a_company_shows_the_sources_spelling(app):
    posting = JobPosting(source="dreamlist", title="Engineer", company_name="Acme")
    assert posting.company_label == "Acme"
    assert JobPosting(source="dreamlist", title="Engineer").company_label is None
