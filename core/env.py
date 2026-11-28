"""The suite's .env: only the one beside its own app.py (#104).

Flask's own loader (the `flask` command) reads the nearest .env in the current
folder or any folder above it, before app.py is imported. A git worktree sits
inside the main checkout with no .env of its own, so `flask db upgrade` there
found the live one and would have changed the live database.

So whatever the `flask` command took from another folder is taken back out: each
name whose value is the other file's. Flask never overrides what you set yourself,
so a different value stays, and wins over .env. (Setting the other file's own value
by hand looks the same as borrowing it, and is refused too: the safe side.)
"""
import os

from dotenv import dotenv_values, find_dotenv, load_dotenv

# The other folder's file that was ignored, for the error when DATABASE_URL is then missing.
ignored = None


def load(root):
    """Read root/.env into the environment. Call before anything reads os.environ."""
    global ignored
    if os.environ.get("FLASK_RUN_FROM_CLI") == "true":
        for name in (".flaskenv", ".env"):
            found = find_dotenv(name, usecwd=True)
            if found and os.path.realpath(os.path.dirname(found)) != os.path.realpath(root):
                ignored = found
                for values in (dotenv_values(found), dotenv_values(found, interpolate=False)):
                    for key, value in values.items():
                        if value is not None and os.environ.get(key) == value:
                            del os.environ[key]
    load_dotenv(os.path.join(root, ".env"))


def why_no_database():
    """The error when DATABASE_URL is missing. Names the ignored file's folder, never what's in it."""
    if ignored:
        return (f"DATABASE_URL isn't set. {ignored} was ignored: Ascend reads only the .env beside its own app.py, so that "
                "a command in a worktree never reaches the live database. Set DATABASE_URL for this command, for example "
                "DATABASE_URL=sqlite:////tmp/scratch.db")
    return ("DATABASE_URL isn't set. Add it to .env, for example "
            "DATABASE_URL=postgresql+psycopg://localhost/ascend (docs/runbooks/phase-3-postgres.md)")
