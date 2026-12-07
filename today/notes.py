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


def todos(day_start_utc):
    """Open todos (oldest first), then the ones ticked since day_start_utc (midnight New York)."""
    rows = (TodayTodo.query
            .filter(db.or_(TodayTodo.done_at.is_(None), TodayTodo.done_at >= day_start_utc))
            .order_by(TodayTodo.created_at, TodayTodo.id).all())
    return [t for t in rows if t.done_at is None] + [t for t in rows if t.done_at is not None]


def add_todo(text):
    todo = TodayTodo(text=text)
    db.session.add(todo)
    db.session.commit()
    return todo


def set_done(todo, done, now_utc=None):
    todo.done_at = (now_utc or datetime.utcnow()) if done else None
    db.session.commit()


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
