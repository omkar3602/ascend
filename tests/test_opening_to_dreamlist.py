"""A lead's opening goes to DreamList with one button, in any stage (#131), and isn't lost when the lead goes."""
import pytest

from app import create_app
from apps.leadpursuit.models import STAGES
from core.db import db
from core.models import CHANNEL_AUTO, CHANNEL_MANUAL, Application, Company, JobPosting
from tests.dbutil import fresh_url

JSON = {"X-Requested-With": "fetch"}
HEAD = "Company,Opening title,Opening link,Recruiter name,Recruiter email\n"
ROWS = HEAD + ("Versana,DevOps Engineer,https://jobs.example/v1,David Kamp,dk@versana.example\n"
               "Cova,Founding Engineer,,Jo Ibe,jo@cova.example\n"
               "Lone,Backend Engineer,https://jobs.example/l1,,\n")


def make(tmp_path, apps=None):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False, **({"apps": apps} if apps else {}))
    with app.app_context():
        db.create_all()
    return app


def keep_all(app):
    from apps.leadpursuit.models import Candidate
    client = app.test_client()
    client.post("/leadpursuit/discover/import", data={"csv_text": ROWS, "day": "2026-11-30"})
    with app.app_context():
        ids = [str(c.id) for c in Candidate.query]
    client.post("/leadpursuit/discover/decide", data={"day": "2026-11-30", "action": "keep-selected", "ids": ids})
    return client


@pytest.fixture
def app(tmp_path):
    return make(tmp_path)


@pytest.fixture
def client(app):
    return keep_all(app)


def opening(title):
    return JobPosting.query.filter_by(title=title, source="import").one()


def cards():
    return Application.query.filter_by(channel=CHANNEL_MANUAL).all()


def lead(company):
    from apps.leadpursuit.models import Contact
    return Contact.query.join(Company).filter(Company.name == company).one()


def add(client, title, headers=JSON, **data):
    return client.post(f"/leadpursuit/openings/{opening(title).id}/dreamlist", data=data, headers=headers)


@pytest.mark.parametrize("stage", [key for key, _, _ in STAGES])
def test_the_card_shows_its_opening_and_the_button_in_every_stage(app, client, stage):
    with app.app_context():
        who = lead("Versana")
        client.post(f"/leadpursuit/{who.id}/stage", data={"stage": stage})
        db.session.expire_all()
        assert lead("Versana").stage == stage
        where = [f'/leadpursuit/openings/{opening("DevOps Engineer").id}/dreamlist']
    page = client.get("/leadpursuit").get_data(as_text=True)
    assert "DevOps Engineer ↗" in page and where[0] in page
    assert "Founding Engineer" in page and "Backend Engineer ↗" in page        # no link; and a company with nobody yet


def test_adding_puts_it_under_to_apply_with_no_referral_or_target(app, client):
    with app.app_context():
        answer = add(client, "DevOps Engineer", next="/leadpursuit").get_json()
        assert answer["ok"] and "In DreamList · To apply" in answer["html"] and "dl-add" not in answer["html"]
        [card] = cards()
        assert (card.status, card.posting.title, card.posting.url, card.posting.company_name) == ("saved", "DevOps Engineer", "https://jobs.example/v1", "Versana")
        assert card.referral_contact_id is None and card.referral_name is None
        assert not Company.query.filter_by(name="Versana").one().is_target
        assert card.posting.company_id == opening("DevOps Engineer").company_id
        for path in ("/leadpursuit", f"/leadpursuit/{lead('Versana').id}", f"/leadpursuit/{lead('Versana').id}/pane", f"/leadpursuit/companies/{card.posting.company_id}"):
            page = client.get(path).get_data(as_text=True)
            assert "In DreamList · To apply" in page and f"/dreamlist/cards/{card.id}?back=" in page, path


def test_twice_is_one_card_and_the_label_follows_its_stage(app, client):
    with app.app_context():
        add(client, "DevOps Engineer")
        assert "already in DreamList" in add(client, "DevOps Engineer").get_json()["message"]
        [card] = cards()
        client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "applied"})
    assert "In DreamList · Applied" in client.get("/leadpursuit").get_data(as_text=True)


def test_one_already_in_dreamlist_says_so_without_adding(app, client):
    with app.app_context():
        from apps.dreamlist import board
        board.add_opening("Cova", "founding engineer", "https://cova.example/jobs/9")   # no link on the lead's: matched by title
        board.add_opening("Versana", "DevOps Engineer", "https://jobs.example/other")   # same title, another link: another opening
        db.session.commit()
        page = client.get("/leadpursuit").get_data(as_text=True)
        assert page.count("In DreamList · To apply") == 1 and f'/openings/{opening("DevOps Engineer").id}/dreamlist' in page
        add(client, "Founding Engineer")
        assert len(cards()) == 2


def test_without_the_script_it_returns_where_you_were(app, client):
    with app.app_context():
        here = f"/leadpursuit/{lead('Versana').id}"
        resp = add(client, "DevOps Engineer", headers={}, next=here)
        assert resp.status_code == 302 and resp.headers["Location"].endswith(here) and len(cards()) == 1


def test_one_autoapply_sent_has_no_button(app, client):
    with app.app_context():
        o = opening("DevOps Engineer")
        db.session.add(Application(posting_id=o.id, channel=CHANNEL_AUTO, status="applied"))
        db.session.commit()
        page = client.get("/leadpursuit").get_data(as_text=True)
        assert "AutoApply · Applied" in page and f"/openings/{o.id}/dreamlist" not in page
        assert add(client, "DevOps Engineer").status_code == 409 and cards() == []


def test_deleting_the_lead_keeps_the_application(app, client):
    with app.app_context():
        add(client, "DevOps Engineer")
        client.post(f"/leadpursuit/{lead('Versana').id}/delete", headers=JSON)
        assert JobPosting.query.filter_by(title="DevOps Engineer", source="import").count() == 0
        [card] = cards()
        assert card.posting.title == "DevOps Engineer" and card.posting.company_name == "Versana"
        assert client.get(f"/dreamlist/cards/{card.id}").status_code == 200


def test_the_card_shows_the_newest_and_counts_the_rest(app, client):
    client.post("/leadpursuit/discover/import", data={"csv_text": HEAD + "Versana,SRE,https://jobs.example/v2,David Kamp,dk@versana.example\n", "day": "2026-11-30"})
    with app.app_context():
        from apps.leadpursuit.models import Candidate
        client.post("/leadpursuit/discover/decide", data={"day": "2026-11-30", "action": f"keep:{Candidate.query.filter_by(opening_title='SRE').one().id}"})
        db.session.add(JobPosting(source="simplify", company_name="Versana", title="From AutoApply", url="https://jobs.example/aa"))
        db.session.commit()
    page = client.get("/leadpursuit").get_data(as_text=True)
    assert "SRE ↗" in page and "DevOps Engineer" not in page and "+1 more" in page and "From AutoApply" not in page


def test_the_live_board_notices(app, client):
    with app.app_context():
        signature = client.get("/leadpursuit/live").get_json()["signature"]
        add(client, "DevOps Engineer")
        added = client.get("/leadpursuit/live").get_json()["signature"]
        client.post(f"/dreamlist/cards/{cards()[0].id}/stage", data={"stage": "applied"})
        assert len({signature, added, client.get("/leadpursuit/live").get_json()["signature"]}) == 3


def test_without_dreamlist_there_is_no_button(tmp_path):
    app = make(tmp_path, ["leadpursuit"])
    client = keep_all(app)
    page = client.get("/leadpursuit").get_data(as_text=True)
    assert "DevOps Engineer ↗" in page and "dl-add" not in page
    with app.app_context():
        assert add(client, "DevOps Engineer").status_code == 404
    assert client.post("/leadpursuit/openings/99999/dreamlist").status_code == 404
