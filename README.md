# Ascend

Omkar's job-search suite: four apps in one Flask process, on one port, behind one Tailscale HTTPS address.

| App | Path | Folder | Data |
|---|---|---|---|
| Today | `/` | `today/` | none: the suite home reads each app's `apps/<app>/today.py` summary and writes nothing |
| AutoApply | `/swipe`, `/history`, … | `apps/autoapply` | `apps/autoapply/instance/jobs.db`, `tsenta_oauth.json`, VAPID key; `apps/autoapply/browser_profiles/` |
| LeadPursuit | `/leads` | `apps/leadpursuit` | `apps/leadpursuit/instance/emailsender.db` |
| TailorKit | `/resume` | `apps/tailorkit` | `apps/tailorkit/instance/` (base resume, one folder per run) |
| DreamList | `/dream` | `apps/dreamlist` | a placeholder page until Phase 5 |

- `app.py`: the one app factory. Each app's `web.py` has an `init_app()`; both SQLite files are Flask-SQLAlchemy binds (`autoapply`, `leadpursuit`) on one `db` in `core/db.py`.
- `core/`: code every app may use: the shared `db`, migrations status, and the suite shell every page uses (`core/static/shell.css`: the design tokens and the sidebar / bottom bar, namespaced `--as-*` / `.as-*`; `core/templates/core/macros.html`: `head()`, `sidebar()`, `bottombar()`, `scripts()`), the installable app's manifest and icons (`python -m core.make_icons`), the one service worker at `/sw.js`, web push for every app (`core/push.py`, with the bell in `core/static/push.js`) and once-a-day background jobs (`core/daily.py`). **An app may import from `core`, never from another app.**
- `ascend`: the one launchd control script (replaces `./autoapply`, `./emailsender`, `./resumetailor`).
- `.env`: the one secrets file (see `.env.example`). `PORT` and `TZ` go in the plist via `./ascend`, not here. AutoApply's live/dry-run mode is "Apply for real" on the Settings page (`/settings`), not an environment variable.
- The plan is in `docs/plan/`; progress in `docs/PROGRESS.md`.

## Setup

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install chrome
cp .env.example .env    # then fill it in
.venv/bin/flask --app app db upgrade   # a fresh machine: build both databases from migrations/
```

## Run

```bash
./ascend start                  # AutoApply reports, applies nothing, until "Apply for real" is on in Settings
./ascend restart                # pick up new code; the Settings switches stay as they are
./ascend status                 # all three apps responding?
./ascend logs
```

`start` refuses to run while any of the old `com.autoapply.server`, `com.emailsender.server` or `com.resumetailor.server` agents is loaded, so the hourly scheduler never runs twice. Every start logs the effective `DRY_RUN`.

AutoApply's tools run from the repo root, e.g. `.venv/bin/python apps/autoapply/tools/tsenta_login.py --check`.

## Database changes

Both databases are managed by `migrations/` (Flask-Migrate, one revision chain with an upgrade per database). The app never creates or changes tables at startup; it logs a warning when a database is behind the code.

```bash
.venv/bin/flask --app app db migrate -m "what changed"   # write a revision from the models; review it
./ascend migrate                                          # live: back up both databases (keeps the newest 10 of each), then upgrade
./ascend restart                                          # load the new code
```

A test fails if a model changes without a migration (`tests/test_migrations.py`).

## Tests

```bash
.venv/bin/python -m pytest -q
```

Runs every app's tests (`apps/*/tests`). The root `conftest.py` points every app's instance folder and the Settings file at a temp folder (so "Apply for real" is off), so tests never touch live data. CI runs the same on Python 3.12 with LibreOffice installed.
