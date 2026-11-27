"""Back up the suite's database before a migration: `python -m core.backup`.

./ascend migrate runs this first and migrates only if it succeeds. Postgres is
dumped with pg_dump (custom format, restore with pg_restore); a SQLite file is
copied with SQLite's online backup, safe while the service runs. Backups go to
instance/backups/ at the repo root (git-ignored), and only the newest
BACKUPS_KEPT (default 10) are kept.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Homebrew's postgresql@17 is keg-only, so its pg_dump isn't on PATH by default.
PG_DUMP_PLACES = ("/opt/homebrew/opt/postgresql@17/bin/pg_dump", "/opt/homebrew/bin/pg_dump", "/usr/local/bin/pg_dump")


def _pg_dump():
    found = os.environ.get("PG_DUMP") or shutil.which("pg_dump")
    for place in (found, *PG_DUMP_PLACES):
        if place and os.path.exists(place):
            return place
    raise RuntimeError("pg_dump not found: install Postgres (brew install postgresql@17) or set PG_DUMP")


def backup(url, folder, keep=10, stamp=None):
    """Back up the database at url into folder; returns the backup's path."""
    os.makedirs(folder, exist_ok=True)
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        name = os.path.basename(parsed.database)
        target = os.path.join(folder, f"{name}.{stamp}")
        source = sqlite3.connect(f"file:{parsed.database}?mode=ro", uri=True)
        try:
            with sqlite3.connect(target) as copy:
                source.backup(copy)
        finally:
            source.close()
        prefix = name + "."
    elif parsed.get_backend_name() == "postgresql":
        target = os.path.join(folder, f"{parsed.database}.{stamp}.dump")
        libpq = parsed.set(drivername="postgresql").render_as_string(hide_password=False)
        done = subprocess.run([_pg_dump(), "--format=custom", f"--file={target}", f"--dbname={libpq}"],
                              capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {done.stderr.strip()}")
        prefix = parsed.database + "."
    else:
        raise RuntimeError(f"can't back up a {parsed.get_backend_name()} database")
    # Names end in a sortable timestamp, so the oldest sort first.
    ours = sorted(f for f in os.listdir(folder) if f.startswith(prefix))
    for old in ours[:-keep] if keep > 0 else []:
        os.remove(os.path.join(folder, old))
        print(f"removed old backup {old}")
    return target


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("DATABASE_URL isn't set in .env - nothing was backed up", file=sys.stderr)
        return 1
    if url.startswith(("postgresql://", "postgres://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    try:
        path = backup(url, os.path.join(ROOT, "instance", "backups"), keep=int(os.environ.get("BACKUPS_KEPT", "10")))
    except Exception as exc:  # noqa: BLE001 - reported, and migrate stops
        print(f"backing up the database failed: {exc}", file=sys.stderr)
        return 1
    print(f"backed up the database to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
