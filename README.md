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
- `core/`: code every app may use: the shared `db`, and the suite shell (`core/static/ascend.css` with the design tokens, `core/templates/core/shell.html` with the sidebar and bottom bar). **An app may import from `core`, never from another app.**
- `ascend`: the one launchd control script (replaces `./autoapply`, `./emailsender`, `./resumetailor`).
- `.env`: the one secrets file (see `.env.example`). `DRY_RUN`, `PORT` and `TZ` go in the plist via `./ascend`, not here.
- The plan is in `docs/plan/`; progress in `docs/PROGRESS.md`.

## Setup

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install chrome
cp .env.example .env    # then fill it in
```

## Run

```bash
./ascend start                  # DRY_RUN=true: AutoApply reports, applies nothing
DRY_RUN=false ./ascend start    # AutoApply really applies
./ascend status                 # all three apps responding?
./ascend logs
```

`start` refuses to run while any of the old `com.autoapply.server`, `com.emailsender.server` or `com.resumetailor.server` agents is loaded, so the hourly scheduler never runs twice. Every start logs the effective `DRY_RUN`.

AutoApply's tools run from the repo root, e.g. `.venv/bin/python apps/autoapply/tools/tsenta_login.py --check`.

## Tests

```bash
.venv/bin/python -m pytest -q
```

Runs every app's tests (`apps/*/tests`). The root `conftest.py` points every app's instance folder at a temp folder and keeps `DRY_RUN` on, so tests never touch live data. CI runs the same on Python 3.12 with LibreOffice installed.
