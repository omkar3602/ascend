"""LinkedIn connection requests from the extension (#167): logged on the lead, never the note."""
from datetime import date, datetime, timedelta

import pytest

from apps.leadpursuit.db import db
from apps.leadpursuit.models import ACT_OUTREACH, ACT_STAGE, STAGE_CONTACTED, STAGE_REACH, STAGE_REPLIED, Company, Contact
from apps.leadpursuit.routes import leads as lead_routes
from apps.leadpursuit.services import connections

EXT = {"Origin": "chrome-extension://abcdefghijklmnop"}


def lead(name="Jane Doe", company="Stripe", linkedin="https://www.linkedin.com/in/jane-doe", stage=STAGE_REACH):
    c = lead_routes._company_named(company)
    contact, _ = lead_routes._add_person(c, {"name": name, "title": "", "email": "", "linkedin_url": linkedin or ""})
    contact.stage = stage
    db.session.commit()
    return contact


def post(client, body, headers=EXT):
    return client.post("/leadpursuit/clip/connection", json=body, headers=headers)


@pytest.mark.parametrize("url, pid", [
    ("https://www.linkedin.com/in/jane-doe", "jane-doe"),
    ("https://linkedin.com/in/Jane-Doe/", "jane-doe"),
    ("https://www.linkedin.com/in/jane-doe/en?trk=x", "jane-doe"),
    ("http://ca.linkedin.com/in/jos%C3%A9-p/", "josé-p"),
    ("https://www.linkedin.com/company/stripe", ""),
    ("https://evil.example/in/jane-doe", ""),
    ("not a link", ""),
    (None, ""),
])
def test_a_profile_is_its_in_id_however_the_link_is_written(url, pid):
    assert connections.profile_id(url) == pid


@pytest.mark.parametrize("headline, company", [
    ("Software Engineer at Stripe", "Stripe"),
    ("Recruiter @ Acme Corp | Hiring engineers", "Acme Corp"),
    ("Talent Partner at Initech, ex-Globex", "Initech"),
    ("Engineer · Building things", ""),
    ("", ""),
])
def test_the_employer_in_a_headline(headline, company):
    assert connections.company_from_headline(headline) == company


def test_a_lead_to_reach_out_is_logged_and_moved_to_contacted(app, client):
    jane = lead()
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/Jane-Doe/?miniProfileUrn=x", "name": "Jane Doe", "add_new": False,
                          "note": "Hi Jane, loved your talk!"}).get_json()
    assert reply["status"] == "logged" and reply["lead"]["id"] == jane.id and reply["lead"]["stage"] == "Contacted"
    assert reply["lead"]["url"] == f"/leadpursuit/{jane.id}" and "moved to Contacted" in reply["message"]
    db.session.refresh(jane)
    assert jane.stage == STAGE_CONTACTED and jane.follow_up_on and jane.last_contact_at and jane.via_effective == "linkedin"
    sent = [a for a in jane.activities if a.kind == ACT_OUTREACH]
    assert [(a.text, a.channel) for a in sent] == [("LinkedIn connection request sent", "linkedin")]
    assert not any("loved your talk" in a.text for a in jane.activities)          # the note is never kept


def test_a_lead_further_along_is_logged_and_not_moved_back(app, client):
    jane = lead(stage=STAGE_REPLIED)
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe", "name": "Jane Doe"}).get_json()
    assert reply["status"] == "logged" and "moved" not in reply["message"]
    db.session.refresh(jane)
    assert jane.stage == STAGE_REPLIED and not [a for a in jane.activities if a.kind == ACT_STAGE]


def test_the_same_request_reported_twice_is_logged_once(app, client):
    jane = lead()
    body = {"profile_url": "https://www.linkedin.com/in/jane-doe", "name": "Jane Doe"}
    assert post(client, body).get_json()["status"] == "logged"
    assert post(client, body).get_json()["status"] == "already"
    db.session.refresh(jane)
    assert len([a for a in jane.activities if a.kind == ACT_OUTREACH]) == 1
    later = datetime.utcnow() + connections.SAME_REQUEST_WITHIN + timedelta(days=1)
    assert connections.record("https://www.linkedin.com/in/jane-doe", when=later).status == "logged"      # a new request weeks later


def test_someone_who_is_not_a_lead_is_left_alone_unless_add_new_is_on(app, client):
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/john-roe", "name": "John Roe", "headline": "Recruiter at Acme"}).get_json()
    assert reply["status"] == "ignored" and reply["lead"] is None and "Add new leads is off" in reply["message"]
    assert Contact.query.count() == 0 and Company.query.count() == 0


def test_add_new_makes_a_lead_under_contacted(app, client):
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/john-roe/", "name": " John  Roe ", "headline": "Recruiter at Acme | Hiring",
                          "company": "", "add_new": True}).get_json()
    assert reply["status"] == "added" and reply["lead"]["company"] == "Acme" and reply["lead"]["stage"] == "Contacted"
    john = Contact.query.one()
    assert (john.full_name, john.title, john.linkedin_url, john.via, john.reached_out_by) == (
        "John Roe", "Recruiter at Acme | Hiring", "https://www.linkedin.com/in/john-roe", "linkedin", "you")
    assert john.stage == STAGE_CONTACTED and john.company.on_leads_board and john.follow_up_on >= date.today()
    assert [a.text for a in john.activities if a.kind == ACT_OUTREACH] == ["LinkedIn connection request sent"]
    assert post(client, {"profile_url": "https://linkedin.com/in/John-Roe", "add_new": True}).get_json()["status"] == "already"
    assert Contact.query.count() == 1                                                  # the same person isn't added twice


def test_the_page_s_company_wins_and_none_at_all_is_said_so(app, client):
    assert post(client, {"profile_url": "https://www.linkedin.com/in/a", "name": "Ann", "headline": "Engineer at Old Co",
                         "company": "New Co", "add_new": True}).get_json()["lead"]["company"] == "New Co"
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/b", "name": "Bo", "headline": "Builder", "add_new": True}).get_json()
    assert reply["lead"]["company"] == connections.UNKNOWN_COMPANY


def test_a_lead_with_the_same_name_and_no_link_is_flagged_not_guessed(app, client):
    jane = lead(linkedin=None)
    for add_new in (False, True):
        reply = post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe-99", "name": "jane  doe", "add_new": add_new}).get_json()
        assert reply["status"] == "possible" and reply["lead"]["id"] == jane.id and "no LinkedIn link" in reply["message"]
    db.session.refresh(jane)
    assert jane.stage == STAGE_REACH and not jane.activities and Contact.query.count() == 1


def test_one_person_on_two_leads_logs_on_the_one_to_reach_out(app, client):
    contacted = lead(company="Old Co", stage=STAGE_CONTACTED)
    fresh = lead(company="Stripe")
    assert post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe"}).get_json()["lead"]["id"] == fresh.id
    db.session.refresh(contacted)
    assert not [a for a in contacted.activities if a.kind == ACT_OUTREACH]


def test_when_it_was_sent_is_kept_but_never_in_the_future_or_long_ago(app, client):
    jane = lead()
    two_hours_ago = (datetime.utcnow() - timedelta(hours=2)).replace(microsecond=0)
    post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe", "sent_at": two_hours_ago.isoformat() + "Z"})
    db.session.refresh(jane)
    assert [a.happened_at for a in jane.activities if a.kind == ACT_OUTREACH] == [two_hours_ago]
    for odd in ("2099-01-01T00:00:00Z", "2001-01-01T00:00:00Z", "soon", 5):
        assert abs(connections_when(odd) - datetime.utcnow()) < timedelta(minutes=1), odd


def connections_when(raw):
    from apps.leadpursuit.routes.clip import _sent_at
    return _sent_at(raw)


@pytest.mark.parametrize("headers, body", [
    ({}, {"profile_url": "https://www.linkedin.com/in/jane-doe"}),                                   # no extension origin
    ({"Origin": "https://www.linkedin.com"}, {"profile_url": "https://www.linkedin.com/in/jane-doe"}),  # a page's script
])
def test_no_website_can_use_it(app, client, headers, body):
    jane = lead()
    assert post(client, body, headers).status_code == 403
    assert client.post("/leadpursuit/clip/connection", data="profile_url=x", headers={**EXT, "Content-Type": "application/x-www-form-urlencoded"}).status_code == 403
    db.session.refresh(jane)
    assert jane.stage == STAGE_REACH


def test_odd_bodies_and_the_ping(app, client):
    assert post(client, {"profile_url": "https://www.linkedin.com/company/x"}).status_code == 400
    assert post(client, {"profile_url": ["x"], "name": {}, "add_new": "yes"}).get_json()["status"] == "invalid"
    assert client.post("/leadpursuit/clip/ping", json={}, headers=EXT).get_json() == {"ok": True}
    assert client.get("/leadpursuit/clip/ping", headers=EXT).status_code == 405


SEARCH = "https://www.linkedin.com/search/results/people/?keywords=Jane%20Doe%20Stripe"


@pytest.mark.parametrize("url, search", [
    (SEARCH, True),
    ("https://linkedin.com/search/results/people?keywords=x", True),
    ("https://www.linkedin.com/search/results/all/?keywords=x", False),
    ("https://www.linkedin.com/in/jane-doe", False),
    ("https://evil.example/search/results/people/?keywords=x", False),
    (None, False),
])
def test_a_people_search_link(url, search):
    assert connections.is_people_search(url) is search


def test_a_lead_with_a_search_link_is_logged_and_gets_the_profile_link(app, client):
    jane = lead(linkedin=SEARCH)
    reply = post(client, {"profile_url": "https://www.linkedin.com/in/Jane-Doe-42/", "name": "Jane  Doe",
                          "headline": "Recruiter at Stripe", "company": "Stripe, Inc.", "add_new": True}).get_json()
    assert reply["status"] == "logged" and reply["lead"]["id"] == jane.id and reply["lead"]["stage"] == "Contacted"
    assert "saved their LinkedIn profile" in reply["message"]
    db.session.refresh(jane)
    assert jane.linkedin_url == "https://www.linkedin.com/in/jane-doe-42" and jane.stage == STAGE_CONTACTED
    assert [a.text for a in jane.activities if a.kind == ACT_OUTREACH] == ["LinkedIn connection request sent"]
    assert Contact.query.count() == 1                                                  # no duplicate, even with Add new leads on
    assert post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe-42"}).get_json()["status"] == "already"   # now matched by profile


def test_a_search_linked_lead_matches_with_no_company_shown(app, client):
    jane = lead(linkedin=SEARCH)
    assert post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe-42", "name": "Jane Doe"}).get_json()["status"] == "logged"
    db.session.refresh(jane)
    assert jane.linkedin_url == "https://www.linkedin.com/in/jane-doe-42"


@pytest.mark.parametrize("second, body", [
    ({"company": "Acme"}, {"name": "Jane Doe"}),                                        # two leads with the name
    (None, {"name": "Jane Doe", "headline": "Engineer at Globex"}),                     # one, at another company
])
def test_a_search_linked_lead_it_can_t_be_sure_of_is_flagged_and_left_alone(app, client, second, body):
    jane = lead(linkedin=SEARCH)
    if second:
        lead(linkedin=SEARCH, **second)
    for add_new in (False, True):
        reply = post(client, {"profile_url": "https://www.linkedin.com/in/jane-doe-42", **body, "add_new": add_new}).get_json()
        assert reply["status"] == "possible" and "search link" in reply["message"]
    db.session.refresh(jane)
    assert jane.linkedin_url == SEARCH and jane.stage == STAGE_REACH and not jane.activities
    assert Contact.query.count() == (2 if second else 1)
