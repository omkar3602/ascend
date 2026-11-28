# Ascend

Omkar's job-search suite: four apps in one Flask app on one port (the website, plus a worker for background work), behind one Tailscale HTTPS address.

| App | Path | Folder | Data |
|---|---|---|---|
| Today | `/` | `today/` | none: the suite home reads each app's `apps/<app>/today.py` summary and writes nothing |
| AutoApply | `/autoapply` | `apps/autoapply` | the database; `apps/autoapply/instance/` (`tsenta_oauth.json`, VAPID key); `apps/autoapply/browser_profiles/` |
| LeadPursuit | `/leadpursuit` | `apps/leadpursuit` | the database; `apps/leadpursuit/instance/` (its daily jobs' and inbox's last run) |
| TailorKit | `/tailorkit` | `apps/tailorkit` | the database; `apps/tailorkit/instance/` (base resume, one folder per run) |
| DreamList | `/dreamlist` | `apps/dreamlist` | the database |

- `app.py`: the one app factory. Each app's `web.py` has an `init_app()`; every table is in the one database (`DATABASE_URL`, Postgres) on one `db` in `core/db.py`. `worker.py` runs the background work in its own process.
- `core/`: code every app may use: the shared `db`, migrations status, and the suite shell every page uses (`core/static/shell.css`: the design tokens and the sidebar / bottom bar, namespaced `--as-*` / `.as-*`; `core/templates/core/macros.html`: `head()`, `sidebar()`, `bottombar()`, `scripts()`), the installable app's manifest and icons (`python -m core.make_icons`), the one service worker at `/sw.js`, web push for every app (`core/push.py`, with the bell in `core/static/push.js`) once-a-day background jobs (`core/daily.py`), the Settings switches (`core/settings.py`), the shared tables (`core/models.py`) and the reader for Duet's inbox repo (`core/github_inbox.py`). **An app may import from `core`, never from another app.**
- `ascend`: the one launchd control script, for both agents (replaces `./autoapply`, `./emailsender`, `./resumetailor`).
- `.env`: the one file for secrets and settings. `.env.example` lists everything it can hold: what each is for, which are needed, and the defaults (a test keeps the list complete). `PORT`, `TZ` and `VAPID_CONTACT_EMAIL` go in the launchd plists via `./ascend` and win over `.env`. Only the `.env` beside `app.py` is read: in a worktree, set `DATABASE_URL` for `flask` commands (#104). AutoApply's live/dry-run mode is "Apply for real" on the Settings page (`/settings`), not an environment variable.
- The plan is in `docs/plan/`; progress in `docs/PROGRESS.md`.

## Setup

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install chrome
cp .env.example .env    # then fill it in
.venv/bin/flask --app app db upgrade   # a fresh machine: build the schema from migrations/
```

## Run

```bash
./ascend start                  # AutoApply reports, applies nothing, until "Apply for real" is on in Settings
./ascend restart                # pick up new code; the Settings switches stay as they are
./ascend status                 # website and worker running? apps responding?
./ascend logs
```

`start` refuses to run while any of the old `com.autoapply.server`, `com.emailsender.server` or `com.resumetailor.server` agents is loaded, so the hourly scheduler never runs twice. `start`, `restart` and `stop` wait until launchd has really removed the old agent; `start` and `restart` try again if launchd refuses, and fail with an error naming anything that isn't running (#83).

AutoApply's tools run from the repo root, e.g. `.venv/bin/python apps/autoapply/tools/tsenta_login.py --check`.

## Database changes

The database is managed by `migrations/` (Flask-Migrate). The app never creates or changes tables at startup; it logs a warning when the database is behind the code.

```bash
.venv/bin/flask --app app db migrate -m "what changed"   # write a revision from the models; review it
./ascend migrate                                          # live: back up the database (keeps the newest 10), then upgrade
./ascend restart                                          # load the new code
```

A test fails if a model changes without a migration (`tests/test_migrations.py`).

## Preview

```bash
.venv/bin/python tools/preview.py          # http://127.0.0.1:8799, a throwaway copy with sample data in every app
```

For checking UI changes in a browser. It has its own temporary database and settings file ("Apply for real" off), runs no background jobs, sends no pushes, never reads the GitHub inbox or the live data, and picks up template edits on reload. `--empty` starts it with no sample data; `--port` picks another port.

## Tests

```bash
.venv/bin/python -m pytest -q -n auto      # the whole suite, in parallel (pytest-xdist; about 45 s on the Mac)
.venv/bin/python -m pytest -q tests/test_settings.py   # just the tests for what you're changing
```

Runs every app's tests (`apps/*/tests`). Each parallel worker gets its own temp folders. The Postgres CI job runs one at a time, since it shares one test database. The root `conftest.py` points every app's instance folder and the Settings file at a temp folder (so "Apply for real" is off), so tests never touch live data. CI runs the same on Python 3.12 with LibreOffice installed.
