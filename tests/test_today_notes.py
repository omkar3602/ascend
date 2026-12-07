"""Today's Notes card (#155): a todo list and a free notes box, kept in Postgres."""
from datetime import datetime, timedelta

import pytest

import today
from app import create_app
from apps.tailorkit.services import jobs as tailor_jobs
from core.db import db
from tests.dbutil import fresh_url
from today import notes
from today.notes import TodayNote, TodayTodo

JSON = {"Accept": "application/json"}


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def no_tailored_resumes(monkeypatch):
    monkeypatch.setattr(tailor_jobs, "all_jobs", lambda: [])


def _page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def test_today_shows_an_empty_notes_card(client):
    html = _page(client)
    assert 'id="notes"' in html and "To do" in html and "Scratchpad" in html
    assert "Nothing to do yet." in html


def test_a_todo_added_shows_on_today_on_any_device(client):
    resp = client.post("/todos", json={"text": "  Email   Priya about the referral "}, headers=JSON)
    assert resp.status_code == 200
    assert "Email Priya about the referral" in resp.get_json()["html"]
    # A second device is just another request: it reads the same table.
    assert "Email Priya about the referral" in _page(client)
    assert TodayTodo.query.count() == 1


def test_a_todo_added_by_a_plain_form_goes_back_to_today(client):
    resp = client.post("/todos", data={"text": "Prep for Stripe"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/#notes")
    assert "Prep for Stripe" in _page(client)


@pytest.mark.parametrize("body", [{"text": "   "}, {"text": 5}, {}, {"text": "x" * (notes.TODO_LIMIT + 1)}])
def test_an_empty_or_too_long_todo_is_refused(client, body):
    assert client.post("/todos", json=body, headers=JSON).status_code == 400
    assert TodayTodo.query.count() == 0


def test_ticking_and_unticking_a_todo(client):
    todo = notes.add_todo("Call recruiter")
    html = client.post(f"/todos/{todo.id}/done", json={"done": True}, headers=JSON).get_json()["html"]
    assert 'class="todo done"' in html and db.session.get(TodayTodo, todo.id).done_at is not None
    html = client.post(f"/todos/{todo.id}/done", json={"done": False}, headers=JSON).get_json()["html"]
    assert 'class="todo done"' not in html and db.session.get(TodayTodo, todo.id).done_at is None


def test_ticking_by_a_plain_form(client):
    todo = notes.add_todo("Call recruiter")
    resp = client.post(f"/todos/{todo.id}/done", data={"done": "1"})
    assert resp.status_code == 302 and db.session.get(TodayTodo, todo.id).done_at is not None


def test_done_needs_true_or_false(client):
    todo = notes.add_todo("Call recruiter")
    assert client.post(f"/todos/{todo.id}/done", json={"done": "yes"}, headers=JSON).status_code == 400


def test_a_ticked_todo_shows_until_midnight_new_york_then_is_gone(app):
    start = today.day_start_utc(datetime(2026, 12, 7, 17, 0))           # Dec 7, 12 PM New York
    open_one = notes.add_todo("Still to do")
    ticked_today = notes.add_todo("Done today")
    ticked_yesterday = notes.add_todo("Done yesterday")
    notes.set_done(ticked_today, True, now_utc=start + timedelta(hours=1))
    notes.set_done(ticked_yesterday, True, now_utc=start - timedelta(minutes=1))
    assert [t.text for t in notes.todos(start)] == ["Still to do", "Done today"]
    assert open_one.done_at is None
    # The next day, the one ticked today is gone too; the open one stays.
    assert [t.text for t in notes.todos(start + timedelta(days=1))] == ["Still to do"]


def test_open_todos_come_before_ticked_ones(app):
    first, second = notes.add_todo("First"), notes.add_todo("Second")
    notes.set_done(first, True)
    assert [t.text for t in notes.todos(today.day_start_utc())] == ["Second", "First"]


def test_deleting_a_todo(client):
    todo = notes.add_todo("Old idea")
    html = client.post(f"/todos/{todo.id}/delete", headers=JSON).get_json()["html"]
    assert "Old idea" not in html and TodayTodo.query.count() == 0


def test_a_missing_todo_is_404(client):
    assert client.post("/todos/999/done", json={"done": True}, headers=JSON).status_code == 404
    assert client.post("/todos/999/delete", headers=JSON).status_code == 404


def test_the_scratchpad_saves_and_keeps_only_the_latest_text(client):
    assert client.post("/notes", json={"text": "first draft"}, headers=JSON).get_json() == {"saved": True}
    assert client.post("/notes", json={"text": "Ask about H-1B <transfer>\nline two"}, headers=JSON).status_code == 200
    assert TodayNote.query.count() == 1 and notes.note_text() == "Ask about H-1B <transfer>\nline two"
    html = _page(client)
    assert "Ask about H-1B &lt;transfer&gt;\nline two</textarea>" in html


def test_the_scratchpad_can_be_emptied(client):
    notes.save_note("something")
    assert client.post("/notes", json={"text": ""}, headers=JSON).status_code == 200
    assert notes.note_text() == ""


def test_the_scratchpad_by_a_plain_form(client):
    resp = client.post("/notes", data={"text": "no script"})
    assert resp.status_code == 302 and notes.note_text() == "no script"


@pytest.mark.parametrize("body", [{"text": 3}, {}, {"text": "x" * (notes.NOTE_LIMIT + 1)}])
def test_the_scratchpad_refuses_what_it_cant_save(client, body):
    notes.save_note("kept")
    assert client.post("/notes", json=body, headers=JSON).status_code == 400
    assert notes.note_text() == "kept"


def test_notes_survive_a_restart(tmp_path):
    url = fresh_url(tmp_path)
    first = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url}, background=False)
    with first.app_context():
        db.create_all()
        notes.save_note("still here")
        notes.add_todo("me too")
        db.session.remove()
    second = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url}, background=False)
    with second.app_context():
        assert notes.note_text() == "still here"
        assert [t.text for t in notes.todos(today.day_start_utc())] == ["me too"]
        db.session.remove()


def test_todo_text_is_escaped(client):
    client.post("/todos", json={"text": "<script>x</script>"}, headers=JSON)
    html = _page(client)
    assert "<script>x</script>" not in html and "&lt;script&gt;x&lt;/script&gt;" in html


def test_today_still_draws_when_the_notes_tables_are_missing(tmp_path):
    """Code pulled before ./ascend migrate: the rest of Today still works."""
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
        TodayTodo.__table__.drop(db.engine)
        resp = app.test_client().get("/")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "Couldn't load your notes just now." in html and "Up next" in html
        db.session.remove()


def test_today_so_far_sits_in_the_title_row_and_the_cards_are_one_compact_row(client):
    """#158: the counters move up beside the title and the app cards become one row, so the
    Notes card shows without scrolling on a small laptop."""
    html = _page(client)
    title_row = html[html.index('<div class="title-row">'):html.index("</header>")]
    assert 'class="so-far"' in title_row and "Today so far" in title_row
    assert '<div class="cards cards-row">' in html
    assert html.index('class="cards cards-row"') < html.index('id="notes"') < html.index('id="up-next"')


# ---------------------------------------------------------------- reorder (#160)

def _texts():
    return [t.text for t in notes.todos(today.day_start_utc())]


def test_new_todos_go_to_the_bottom(app):
    for text in ("a", "b", "c"):
        notes.add_todo(text)
    assert _texts() == ["a", "b", "c"]


def test_reordering_saves_the_new_order(client):
    a, b, c = (notes.add_todo(t) for t in ("a", "b", "c"))
    resp = client.post("/todos/order", json={"ids": [c.id, a.id, b.id]}, headers=JSON)
    assert resp.status_code == 200
    html = resp.get_json()["html"]
    assert html.index(">c<") < html.index(">a<") < html.index(">b<")
    assert _texts() == ["c", "a", "b"]
    page = _page(client)   # a reload, or the phone, shows the same order
    assert page.index(">c<") < page.index(">a<") < page.index(">b<")


def test_a_reorder_from_an_out_of_date_page_moves_only_what_it_names(app):
    a, b, c = (notes.add_todo(t) for t in ("a", "b", "c"))
    d = notes.add_todo("added on the phone")   # the laptop's page doesn't know about d
    notes.reorder([b.id, a.id, 9999])
    assert _texts() == ["b", "a", "c", "added on the phone"]
    notes.reorder([d.id, c.id])
    assert _texts() == ["b", "a", "added on the phone", "c"]


def test_ticked_todos_stay_below_and_untick_back_into_place(app):
    a, b, c = (notes.add_todo(t) for t in ("a", "b", "c"))
    notes.set_done(a, True)
    notes.reorder([c.id, b.id, a.id])   # a ticked one in the list is ignored
    assert _texts() == ["c", "b", "a"]
    notes.set_done(a, False)
    assert _texts() == ["a", "c", "b"]


def test_moving_one_place_by_the_plain_form(client):
    a, b, c = (notes.add_todo(t) for t in ("a", "b", "c"))
    resp = client.post(f"/todos/{c.id}/move", data={"direction": "up"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/#notes")
    assert _texts() == ["a", "c", "b"]
    client.post(f"/todos/{a.id}/move", json={"direction": "up"}, headers=JSON)   # already at the top
    client.post(f"/todos/{a.id}/move", json={"direction": "down"}, headers=JSON)
    assert _texts() == ["c", "a", "b"]


@pytest.mark.parametrize("body", [{}, {"ids": "1,2"}, {"ids": [1, "2"]}, {"ids": [True]}])
def test_a_bad_order_is_refused(client, body):
    notes.add_todo("a")
    assert client.post("/todos/order", json=body, headers=JSON).status_code == 400


def test_a_bad_move_is_refused(client):
    a = notes.add_todo("a")
    assert client.post(f"/todos/{a.id}/move", json={"direction": "sideways"}, headers=JSON).status_code == 400
    assert client.post("/todos/9999/move", json={"direction": "up"}, headers=JSON).status_code == 404


def test_rows_without_a_position_still_sort_and_reorder(app):
    """Rows that somehow lack a position sit where their id puts them, and a reorder fixes them up."""
    a, b, c = (notes.add_todo(t) for t in ("a", "b", "c"))
    for t in (a, b, c):
        t.position = None
    db.session.commit()
    assert _texts() == ["a", "b", "c"]
    notes.reorder([c.id, a.id, b.id])
    assert _texts() == ["c", "a", "b"]
    assert len({t.position for t in TodayTodo.query}) == 3


def test_only_open_todos_get_a_drag_handle(client):
    a, b = notes.add_todo("open one"), notes.add_todo("ticked one")
    notes.set_done(b, True)
    html = _page(client)
    assert html.count('class="todo-handle"') == 1
    assert 'aria-label="Move: open one"' in html and 'id="todo-move-help"' in html
