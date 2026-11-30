from datetime import date, datetime, timedelta

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Company, Contact, LeadActivity, SearchRun

FETCH = {"X-Requested-With": "fetch"}


def _lead(name="Jane Doe", email="jane@acme.com", company="Acme", stage="reach", linkedin=None):
    co = Company.query.filter_by(name=company).first() or Company(name=company, normalized_name=company.lower(), on_leads_board=True)
    db.session.add(co); db.session.flush()
    run = SearchRun(company_id=co.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    c = Contact(company_id=co.id, first_surfaced_run_id=run.id, dedupe_key=name, first_name=name.split()[0], full_name=name,
                email=email, linkedin_url=linkedin, stage=stage)
    db.session.add(c); db.session.commit()
    return c


def test_board_has_the_shared_stages_and_shows_linkedin_only_leads(client, app):
    _lead("Li Only", email=None, linkedin="https://www.linkedin.com/in/lionly")
    _lead("Has Email", email="h@x.com", stage="interviewing")
    body = client.get("/leadpursuit").get_data(as_text=True)
    assert "Li Only" in body and "Has Email" in body
    for label in ("To reach out", "Contacted", "Follow up", "Replied", "Interviewing", "Closed"):
        assert label in body
    assert "Need email" not in body and "Gmail" not in body


def test_root_redirects_to_leads(client, app):
    assert client.get("/leadpursuit/").headers["Location"].endswith("/leadpursuit")  # "/" is AutoApply's in the suite


def test_columns_follow_the_stored_stage_and_companies_without_people_wait_in_reach(app):
    from apps.leadpursuit.routes.leads import _board
    db.session.add(Company(name="Lumen", normalized_name="lumen", on_leads_board=True)); db.session.commit()
    _lead("Jane Doe", stage="replied")
    _lead("Sam Roe", "sam@acme.com", stage="closed")
    columns = _board()
    assert [r["contact"].display_name for r in columns["replied"]] == ["Jane Doe"]
    assert [r["contact"].display_name for r in columns["closed"]] == ["Sam Roe"]
    assert [r["company"].name for r in columns["reach"]] == ["Lumen"]


def test_companies_only_another_app_knows_stay_off_the_board(app):
    """Phase 3: AutoApply's companies share the table but aren't leads."""
    from apps.leadpursuit.routes.leads import _board
    db.session.add(Company(name="Initech", normalized_name="initech")); db.session.commit()
    assert _board()["reach"] == []


def test_due_follow_ups_move_to_follow_up_when_the_board_is_viewed(client, app):
    a = _lead("Ann A", "a@x.com", stage="contacted")
    b = _lead("Bob B", "b@x.com", stage="contacted")
    c = _lead("Cy C", "c@x.com", stage="replied")
    a.follow_up_on = date.today() + timedelta(days=1)
    b.follow_up_on = date.today()
    c.follow_up_on = date.today() - timedelta(days=3)  # only Contacted leads move
    db.session.commit()
    body = client.get("/leadpursuit").get_data(as_text=True)
    assert "1 to follow up" in body and "follow-up due" in body
    stages = {x.full_name: x.stage for x in Contact.query}
    assert stages == {"Ann A": "contacted", "Bob B": "follow", "Cy C": "replied"}
    bob = Contact.query.filter_by(full_name="Bob B").one()
    assert bob.activities[0].text == "Contacted → Follow up (follow-up date reached)"


def test_follow_up_is_one_week_after_the_local_day_you_messaged(app):
    from apps.leadpursuit.models import ACT_OUTREACH, local_date
    c = _lead()
    when = datetime(2026, 11, 20, 2, 30)  # 2:30 UTC = the evening of Nov 19 in New York
    c.log_contact(ACT_OUTREACH, when, "email")
    db.session.commit()
    assert local_date(when) == date(2026, 11, 19)
    assert c.follow_up_on == date(2026, 11, 26) and c.stage == "contacted"


def test_live_poll_moves_due_leads_and_changes_the_signature(client, app):
    c = _lead(stage="contacted")
    c.follow_up_on = date.today() + timedelta(days=1)
    db.session.commit()
    first = client.get("/leadpursuit/live").get_json()
    assert first["moved"] == 0 and first["follow_ups_due"] == 0
    assert client.get("/leadpursuit/live").get_json()["signature"] == first["signature"]  # nothing changed
    c = db.session.get(Contact, c.id)
    c.follow_up_on = date.today()
    db.session.commit()
    second = client.get("/leadpursuit/live").get_json()
    assert second["moved"] == 1 and second["follow_ups_due"] == 1 and second["signature"] != first["signature"]
    frag = client.get("/leadpursuit/board-fragment")
    html = frag.get_data(as_text=True)
    assert frag.headers["X-Board-Signature"] == second["signature"] and frag.headers["X-Follow-Ups-Due"] == "1"
    assert 'id="col-follow"' in html and "Jane Doe" in html and "<html" not in html


def test_add_by_hand_with_via_who_started_and_stage(client, app):
    client.post("/leadpursuit/add", data={"company": "Lumen Robotics", "website": "www.lumen.dev"})
    client.post("/leadpursuit/add", data={"company": "Acme", "name": "Ann Lee", "linkedin_url": "linkedin.com/in/annlee/?trk=x",
                                    "via": "linkedin", "reached_out_by": "them", "note": "Met at the career fair"})
    client.post("/leadpursuit/add", data={"company": "Beta", "name": "Bo Chu", "email": "Bo@Beta.io", "via": "both", "stage": "interviewing"})
    client.post("/leadpursuit/add", data={"company": "  "})                         # no name -> nothing
    client.post("/leadpursuit/add", data={"company": "Bad", "email": "nope"})       # junk email -> nothing
    client.post("/leadpursuit/add", data={"company": "Bad", "linkedin_url": "https://example.com/x"})  # not LinkedIn
    assert {c.name for c in Company.query} == {"Lumen Robotics", "Acme", "Beta"}
    assert Company.query.filter_by(name="Lumen Robotics").one().domain == "lumen.dev"
    ann = Contact.query.filter_by(full_name="Ann Lee").one()
    assert ann.linkedin_url == "https://linkedin.com/in/annlee" and ann.email is None
    assert (ann.via, ann.reached_out_by, ann.stage) == ("linkedin", "them", "replied")
    assert {a.kind for a in ann.activities} >= {"reply", "note", "stage"}
    bo = Contact.query.filter_by(full_name="Bo Chu").one()
    assert (bo.email, bo.via, bo.stage, bo.reached_out_by) == ("bo@beta.io", "both", "interviewing", "you")


def test_add_person_to_a_company_card(client, app):
    co = Company(name="Lumen", normalized_name="lumen", on_leads_board=True); db.session.add(co); db.session.commit()
    client.post(f"/leadpursuit/company/{co.id}/person", data={"name": "Ana Ruiz", "email": "Ana@Lumen.dev "})
    c = Contact.query.one()
    assert (c.email, c.first_name, c.last_name, c.email_source, c.via, c.stage) == ("ana@lumen.dev", "Ana", "Ruiz", "manual", "email", "reach")
    # The same email again doesn't duplicate; a LinkedIn link fills in the same person.
    client.post(f"/leadpursuit/company/{co.id}/person", data={"email": "ana@lumen.dev", "linkedin_url": "https://linkedin.com/in/ana"})
    client.post(f"/leadpursuit/company/{co.id}/person", data={"email": "not an email"})
    client.post(f"/leadpursuit/company/{co.id}/person", data={})
    assert Contact.query.count() == 1 and Contact.query.one().linkedin_url == "https://linkedin.com/in/ana"


def test_logging_moves_the_lead_along_but_never_backwards(client, app):
    c = _lead()
    resp = client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "linkedin", "text": "Sent a connection note"}, headers=FETCH)
    assert resp.get_json()["ok"]
    c = db.session.get(Contact, c.id)
    assert c.stage == "contacted" and c.follow_up_on == date.today() + timedelta(days=7)
    assert c.via == "both"  # had an email, now messaged on LinkedIn too
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "reply", "channel": "linkedin", "text": "Let's talk Tuesday",
                                            "date": (date.today() - timedelta(days=2)).isoformat()})
    c = db.session.get(Contact, c.id)
    assert c.stage == "replied" and c.follow_up_on is None
    client.post(f"/leadpursuit/{c.id}/stage", data={"stage": "interviewing"})
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email"})
    assert db.session.get(Contact, c.id).stage == "interviewing"
    # A note needs text; an unknown kind is refused.
    assert client.post(f"/leadpursuit/{c.id}/log", data={"kind": "note"}, headers=FETCH).status_code == 400
    assert client.post(f"/leadpursuit/{c.id}/log", data={"kind": "bogus", "text": "x"}, headers=FETCH).status_code == 400
    texts = [a.text for a in db.session.get(Contact, c.id).activities]
    assert "Let's talk Tuesday" in texts and "Replied → Interviewing" in texts


def test_stage_change_is_logged_and_closing_clears_the_follow_up(client, app):
    c = _lead(stage="contacted")
    c.follow_up_on = date.today()
    db.session.commit()
    client.post(f"/leadpursuit/{c.id}/stage", data={"stage": "closed"})
    c = db.session.get(Contact, c.id)
    assert c.stage == "closed" and c.follow_up_on is None and c.stage_changed_at is not None
    assert c.activities[0].kind == "stage" and c.activities[0].text == "Contacted → Closed"
    assert client.post(f"/leadpursuit/{c.id}/stage", data={"stage": "nope"}, headers=FETCH).status_code == 400


def test_edit_details_and_delete_entries_and_leads(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/edit", data={"name": "Jane Q Doe", "title": "Recruiter", "email": "", "linkedin_url": "https://linkedin.com/in/jq",
                                             "via": "linkedin", "reached_out_by": "them", "follow_up_on": "2026-12-01"})
    c = db.session.get(Contact, c.id)
    assert (c.full_name, c.first_name, c.last_name, c.email, c.via, c.reached_out_by, c.follow_up_on) == (
        "Jane Q Doe", "Jane", "Q Doe", None, "linkedin", "them", date(2026, 12, 1))
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "note", "text": "Prefers mornings"})
    note = LeadActivity.query.filter_by(text="Prefers mornings").one()
    client.post(f"/leadpursuit/activity/{note.id}/delete")
    assert LeadActivity.query.filter_by(text="Prefers mornings").count() == 0
    resp = client.post(f"/leadpursuit/{c.id}/delete", headers=FETCH)
    assert resp.get_json()["gone"] and Contact.query.count() == 0 and LeadActivity.query.count() == 0


def test_remove_company_card_only_without_people(client, app):
    lone = Company(name="Lone", normalized_name="lone", on_leads_board=True); db.session.add(lone); db.session.commit()
    c = _lead(company="Busy")
    client.post(f"/leadpursuit/company/{lone.id}/remove")
    assert client.post(f"/leadpursuit/company/{c.company_id}/remove", headers=FETCH).status_code == 409
    assert {co.name for co in Company.query} == {"Busy"}


def test_board_cards_open_the_lead_in_the_drawer(client, app):
    c = _lead()
    body = client.get("/leadpursuit").get_data(as_text=True)
    assert f'data-open-pane="/leadpursuit/{c.id}/pane"' in body
    assert 'id="drawer"' in body and 'data-drag-handle' in body and 'draggable' not in body
    pane = client.get(f"/leadpursuit/{c.id}/pane").get_data(as_text=True)
    assert "Log it" in pane and "History" in pane and "Edit details" in pane


def test_navbar_is_leads_and_discover(client, app):
    body = client.get("/leadpursuit").get_data(as_text=True)
    start = body.index('<nav class="tabs">')  # LeadPursuit's own tabs, after the suite sidebar
    nav = body[start:body.index("</nav>", start)]
    labels = [label for label in ("Leads", "Discover", "Find", "Drafts", "Inbox", "Settings") if f"<span>{label}</span>" in nav]
    assert sorted(labels, key=nav.index) == ["Leads", "Discover"]   # Find went in Phase 7 (#42)


def test_leaving_follow_up_removes_the_due_tag(client, app):
    leads = {stage: _lead(f"P {stage}", f"{stage}@x.com", stage="follow") for stage in ("replied", "reach", "interviewing", "contacted")}
    for c in leads.values():
        c.follow_up_on = date.today() - timedelta(days=2)
    db.session.commit()
    assert all(c.follow_up_due for c in leads.values())
    for stage, c in leads.items():
        client.post(f"/leadpursuit/{c.id}/stage", data={"stage": stage}, headers=FETCH)
    for stage, c in leads.items():
        c = db.session.get(Contact, c.id)
        assert c.stage == stage and not c.follow_up_due, stage
    # Back to Contacted means a fresh week, so it doesn't bounce straight back.
    contacted = db.session.get(Contact, leads["contacted"].id)
    assert contacted.follow_up_on == date.today() + timedelta(days=7)
    client.get("/leadpursuit/live")
    assert db.session.get(Contact, contacted.id).stage == "contacted"
    assert db.session.get(Contact, leads["replied"].id).follow_up_on is None
    body = client.get("/leadpursuit").get_data(as_text=True)
    assert "follow-up due" not in body and 'id="due-count" hidden' in body


def _days_ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


def test_follow_up_always_comes_from_the_most_recent_message(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email", "text": "first", "date": _days_ago(2)})
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email", "text": "older one logged late", "date": _days_ago(5)})
    c = db.session.get(Contact, c.id)
    assert c.follow_up_on == date.today() + timedelta(days=5)  # from the 2-days-ago message, not the late-logged older one
    assert c.stage == "contacted"


def test_editing_a_date_recalculates_the_follow_up_and_moves_the_lead(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "linkedin", "text": "hi"})
    entry = LeadActivity.query.filter_by(contact_id=c.id, kind="outreach").one()
    # Re-date it 8 days back: follow-up is now past, so it moves to Follow up.
    client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": _days_ago(8), "text": "hi there"})
    c = db.session.get(Contact, c.id)
    assert c.follow_up_on == date.today() - timedelta(days=1) and c.stage == "follow"
    assert db.session.get(LeadActivity, entry.id).text == "hi there"
    # Back to yesterday: not due any more, so the automatic move is undone.
    client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": _days_ago(1), "text": "hi there"})
    c = db.session.get(Contact, c.id)
    assert c.follow_up_on == date.today() + timedelta(days=6) and c.stage == "contacted"
    assert c.last_contact_at.date() <= date.today()
    # Future dates and empty dates are refused.
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": tomorrow}, headers=FETCH).status_code == 400
    assert client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": ""}, headers=FETCH).status_code == 400


def test_a_follow_up_you_moved_by_hand_stays_put(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email", "date": _days_ago(1)})
    client.post(f"/leadpursuit/{c.id}/stage", data={"stage": "follow"})
    entry = LeadActivity.query.filter_by(contact_id=c.id, kind="outreach").one()
    client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": _days_ago(2), "text": ""})
    assert db.session.get(Contact, c.id).stage == "follow"


def test_removing_the_latest_message_falls_back_to_the_one_before(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email", "date": _days_ago(4)})
    client.post(f"/leadpursuit/{c.id}/log", data={"kind": "outreach", "channel": "email", "date": _days_ago(1)})
    latest = LeadActivity.query.filter_by(contact_id=c.id, kind="outreach").order_by(LeadActivity.happened_at.desc()).first()
    client.post(f"/leadpursuit/activity/{latest.id}/delete")
    c = db.session.get(Contact, c.id)
    assert c.follow_up_on == date.today() + timedelta(days=3)
    assert local_date_of(c.last_contact_at) == date.today() - timedelta(days=4)


def test_stage_entries_can_be_redated_but_keep_their_text(client, app):
    c = _lead()
    client.post(f"/leadpursuit/{c.id}/stage", data={"stage": "interviewing"})
    entry = LeadActivity.query.filter_by(contact_id=c.id, kind="stage").one()
    client.post(f"/leadpursuit/activity/{entry.id}/edit", data={"date": _days_ago(3), "text": "ignored"})
    entry = db.session.get(LeadActivity, entry.id)
    assert entry.text == "To reach out → Interviewing" and entry.happened_at.date() == date.today() - timedelta(days=3)
    pane = client.get(f"/leadpursuit/{c.id}/pane").get_data(as_text=True)
    assert "timeline-edit-form" in pane and f'value="{_days_ago(3)}"' in pane


def local_date_of(dt):
    from apps.leadpursuit.models import local_date
    return local_date(dt)


def test_to_reach_out_cards_have_a_quick_delete_and_the_column_can_be_cleared(client, app):
    a, b = _lead("Ann One", email="a@x.com", company="A"), _lead("Bo Two", email="b@x.com", company="B")
    kept = _lead("Cy Three", email="c@x.com", company="C", stage="contacted")
    body = client.get("/leadpursuit/board-fragment").get_data(as_text=True)
    assert body.count('class="kcard-delete"') == 2 and body.count("Not interested - remove") == 2 and "kcard-x" not in body and f"/leadpursuit/{a.id}/delete" in body and f"/leadpursuit/{kept.id}/delete" not in body  # To reach out only
    assert "Clear all" in body and "Delete all 2 leads in To reach out" in body
    resp = client.post(f"/leadpursuit/{a.id}/delete")                               # the remove link on a card
    assert resp.status_code == 302 and Contact.query.count() == 2
    assert "Delete all 1 lead in To reach out" in client.get("/leadpursuit/board-fragment").get_data(as_text=True)
    resp = client.post("/leadpursuit/clear-reach")                                  # Clear all
    assert resp.status_code == 302
    assert [c.full_name for c in Contact.query.all()] == ["Cy Three"]         # contacted leads are never touched
    assert "Clear all" not in client.get("/leadpursuit/board-fragment").get_data(as_text=True)


def test_the_lead_shows_the_companys_openings_above_history(client, app):
    from apps.leadpursuit.models import JobOpening
    c = _lead()
    db.session.add_all([JobOpening(company_id=c.company_id, source="import", title="Data Scientist", url="https://acme.com/j/1"),
                        JobOpening(company_id=c.company_id, source="import", title="AI Engineer")])
    db.session.commit()
    for url in (f"/leadpursuit/{c.id}", f"/leadpursuit/{c.id}/pane"):
        body = client.get(url).get_data(as_text=True)
        assert body.index("Openings") < body.index("History")
        assert 'href="https://acme.com/j/1"' in body and "Data Scientist ↗" in body and "AI Engineer" in body and "no link" in body
    other = _lead("Solo", email="s@x.com", company="Solo")
    assert "No openings for Solo yet" in client.get(f"/leadpursuit/{other.id}").get_data(as_text=True)


def test_deleting_the_last_lead_removes_their_company(client, app):
    """#117: from any column, so a company card never appears in To reach out in their place."""
    a, b = _lead("Ann One", email="a@x.com", company="Acme"), _lead("Bo Two", email="b@x.com", company="Acme", stage="contacted")
    client.post(f"/leadpursuit/{a.id}/delete")
    assert Company.query.one().on_leads_board                                  # Bo is still there
    assert client.post(f"/leadpursuit/{b.id}/delete", headers=FETCH).get_json()["message"] == "Removed Bo Two and Acme."
    assert Company.query.count() == 0 and "Acme" not in client.get("/leadpursuit/board-fragment").get_data(as_text=True)


def test_clear_all_removes_the_companies_it_empties_only(client, app):
    _lead("Ann One", email="a@x.com", company="Gone")
    _lead("Bo Two", email="b@x.com", company="Busy"); _lead("Cy Three", email="c@x.com", company="Busy", stage="contacted")
    db.session.add(Company(name="Lone", normalized_name="lone", on_leads_board=True)); db.session.commit()   # added without a person
    client.post("/leadpursuit/clear-reach")
    assert {c.name for c in Company.query} == {"Busy", "Lone"}


def test_a_company_the_suite_still_needs_only_leaves_the_board(client, app):
    from apps.leadpursuit.models import JobOpening
    from core.models import ResumeVersion
    target, tailored = _lead("Ann One", email="a@x.com", company="Target"), _lead("Bo Two", email="b@x.com", company="Tailored")
    target.company.is_target = True          # on DreamList's target list, so AutoApply never applies there
    role = JobOpening(company_id=tailored.company_id, source="import", title="Data Scientist")
    db.session.add(role); db.session.flush()
    db.session.add(ResumeVersion(run_id="20261129-090000-abcd", posting_id=role.id)); db.session.commit()
    for lead in (target, tailored):
        assert client.post(f"/leadpursuit/{lead.id}/delete").status_code == 302
    assert {(c.name, c.is_target, c.on_leads_board) for c in Company.query} == {("Target", True, False), ("Tailored", False, False)}
    assert JobOpening.query.one().title == "Data Scientist"
    html = client.get("/leadpursuit/board-fragment").get_data(as_text=True)
    assert "Target" not in html and "Tailored" not in html
