"""Today's Notes card (#155): a todo list and one free notes box.

Today's own two tables, the only thing Today writes; it still only reads from the
apps. Kept in Postgres, not the browser, so laptop and phone show the same notes.
The notes box keeps only its current text: no history, no versions.
"""
from datetime import datetime

from core.db import db

NOTE_LIMIT = 20_000   # characters in the notes box
TODO_LIMIT = 300      # characters in one todo


class TodayNote(db.Model):
    """The notes box: one row, its current text."""

    __tablename__ = "today_notes"

    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text, nullable=False, default="")


class TodayTodo(db.Model):
    """One todo. Ticked ones show until the end of the New York day they were ticked."""

    __tablename__ = "today_todos"

    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    done_at = db.Column(db.DateTime, index=True)   # naive UTC; empty while open
    position = db.Column(db.Integer)   # where it sits in the list (#160); lower is higher up


def note_text():
    row = db.session.get(TodayNote, 1)
    return row.text if row else ""


def save_note(text):
    """Replace the notes box's text (last save wins)."""
    row = db.session.get(TodayNote, 1)
    if row is None:
        row = TodayNote(id=1, text="")
        db.session.add(row)
    row.text = text
    db.session.commit()
    return row.text


def _place(todo):
    """Sort key: its saved position (a row without one sits where its id would)."""
    return (todo.position if todo.position is not None else todo.id, todo.id)


def todos(day_start_utc):
    """Open todos in their saved order, then the ones ticked since day_start_utc (midnight New York)."""
    rows = (TodayTodo.query
            .filter(db.or_(TodayTodo.done_at.is_(None), TodayTodo.done_at >= day_start_utc))
            .all())
    rows.sort(key=_place)
    return [t for t in rows if t.done_at is None] + [t for t in rows if t.done_at is not None]


def _open_todos():
    return sorted(TodayTodo.query.filter(TodayTodo.done_at.is_(None)).all(), key=_place)


def add_todo(text):
    """A new todo goes to the bottom of the list."""
    last = db.session.query(db.func.max(db.func.coalesce(TodayTodo.position, TodayTodo.id))).scalar()
    todo = TodayTodo(text=text, position=(last or 0) + 1)
    db.session.add(todo)
    db.session.commit()
    return todo


def set_done(todo, done, now_utc=None):
    todo.done_at = (now_utc or datetime.utcnow()) if done else None
    db.session.commit()


def reorder(ids):
    """Put the open todos named in ids in that order (#160).

    Only the todos named move, and only among the places they held, so an order sent
    from a page that's out of date (a todo added on the phone since) leaves the rest
    where they are. Ids that aren't open todos are ignored.
    """
    _spread_ties()
    by_id = {t.id: t for t in _open_todos()}
    named = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
    places = sorted(t.position for t in named)
    for todo, place in zip(named, places):
        todo.position = place
    db.session.commit()


def move(todo, step):
    """Move an open todo one place up (step -1) or down (step 1)."""
    rows = _open_todos()
    if todo not in rows:
        return
    i = rows.index(todo)
    j = i + step
    if 0 <= j < len(rows):
        rows[i], rows[j] = rows[j], rows[i]
        reorder([t.id for t in rows])


def _spread_ties():
    """Give every todo its own position (rows from before #160 may share one)."""
    rows = sorted(TodayTodo.query.all(), key=_place)
    if all(t.position is not None for t in rows) and len({t.position for t in rows}) == len(rows):
        return
    for n, todo in enumerate(rows, start=1):
        todo.position = n


def delete_todo(todo):
    db.session.delete(todo)
    db.session.commit()


def clean(value, limit):
    """The text to save, or (None, why) when it can't be."""
    if not isinstance(value, str):
        return None, "send text"
    if len(value) > limit:
        return None, f"keep it under {limit:,} characters"
    return value, None
