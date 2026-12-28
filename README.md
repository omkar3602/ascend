# Ascend

A job-search suite: four apps in one Flask app on one port (the website, plus a worker for background work), behind one Tailscale HTTPS address. It installs on a phone as one app and works the same on a laptop.

<table>
  <tr>
    <td width="76%"><img src="docs/images/today.png" alt="Today on a laptop: what's waiting in each app"></td>
    <td width="24%"><img src="docs/images/today-phone.png" alt="Today on a phone"></td>
  </tr>
</table>

| App | What it does |
|---|---|
| **Today** | One card per app and what's waiting on you, plus a Notes card: a todo list and a scratchpad, the same on every device. One push at 10 AM on weekdays sums it up. |
| [**LeadPursuit**](#leadpursuit) | People to reach out to: each day's leads to review, and a board from first message to interview. |
| [**DreamList**](#dreamlist) | The roles you apply to yourself, at your target companies. |
| [**TailorKit**](#tailorkit) | A one-page resume tailored to a job, and a short message to one person about it. |
| [**AutoApply**](#autoapply) | New-grad jobs to swipe through, and an hourly run that applies through Tsenta. |

Applications you send and ones the automation sends stay in separate apps: AutoApply skips every company on DreamList's target list.

> Every person, company and job in these pictures is made up. They come from a throwaway copy of the suite ([how](#pictures)).

## AutoApply

<table>
  <tr>
    <td width="27%"><img src="docs/images/swipe.gif" alt="Swiping a job left to pass and right to apply"></td>
    <td width="73%"><img src="docs/images/autoapply.png" alt="Hourly runs on a laptop: what each run found, passed and skipped"></td>
  </tr>
</table>

- **Swipe mode:** left passes, right applies. There are buttons, optional arrow keys and an undo for the last pass.
- **Hourly run:** on weekdays, 6 AM to 9 PM, it takes jobs posted in the last 3 hours from Tsenta, Simplify and JobRight through a set of rules: title, location (US or Canada), experience, age and more. A job with no posting time it can trust (JobRight's "Reposted ...") counts its age from when a run first saw it, as long as the run before had seen that source within the hour.
- **Reports by default:** it submits nothing until "Hourly run applies for real" is on in Settings. Then it's capped per run and per day, with one application per company a day, and none to a company that sent you a rejection email in the last 14 days. Jobs you swipe right on are always sent.
- **Explains itself:** every run lists what it found and why each job was skipped.

More in [apps/autoapply](apps/autoapply/README.md).

## LeadPursuit

<table>
  <tr>
    <td width="76%"><img src="docs/images/leads.png" alt="The Leads board on a laptop, from To reach out to Closed"></td>
    <td width="24%"><img src="docs/images/leads-discover-phone.png" alt="Discover on a phone: keep or dismiss each lead"></td>
  </tr>
</table>

- **Discover:** each weekday's leads wait for Keep or Dismiss.
- **Leads:** a board with the history of every message, and a follow-up date that moves a lead to Follow up when it's due.
- **Company pages:** everyone you know there, its openings and every application.

More in [apps/leadpursuit](apps/leadpursuit/README.md).

## DreamList

<img src="docs/images/dreamlist-board.gif" alt="Dragging a card from To apply to Applied">

<table>
  <tr>
    <td width="76%"><img src="docs/images/dreamlist-discover.png" alt="DreamList's Discover on a laptop: the day's openings with Keep and Dismiss"></td>
    <td width="24%"><img src="docs/images/dreamlist-discover-phone.png" alt="DreamList's Discover on a phone"></td>
  </tr>
</table>

- **Discover:** the day's openings at your target companies, each listed once.
- **Applications:** a board from To apply to Offer, with the tailored resume and the referral on each card, and a nudge after 14 quiet days.

## TailorKit

<table>
  <tr>
    <td width="76%"><img src="docs/images/tailorkit.png" alt="Tailoring a resume on a laptop: the job description and the projects to include"></td>
    <td width="24%"><img src="docs/images/reachout-phone.png" alt="A LinkedIn note on a phone, with the resume facts it used"></td>
  </tr>
</table>

- **Resume:** paste a job description, get a one-page PDF and Word file. Names, titles, dates and employers are always restored from the base resume.
- **Reachout:** a LinkedIn note or an email, asking for a quick chat or a referral, from the base resume's facts, with the facts it used listed. Optional instructions shape a single message. You send it yourself.

More in [apps/tailorkit](apps/tailorkit/README.md).

## How it's built

**Stack:** Python 3.12 · Flask · SQLAlchemy · Postgres 17 · Flask-Migrate · Playwright · Tsenta's MCP server · Azure OpenAI · web push · launchd · Tailscale

```mermaid
flowchart LR
  phone[Phone and laptop] -->|Tailscale HTTPS| web[Website: app.py]
  subgraph mac[Mac]
    web --> db[(Postgres)]
    worker[Worker: worker.py] --> db
  end
  worker -->|applies| tsenta[Tsenta]
  worker -->|reads daily files| inbox[Inbox repo on GitHub]
  worker -->|tailors resumes| llm[Azure OpenAI]
  web -->|drafts messages| llm
  worker -->|push| phone
```

| App | Path | Folder | Data |
|---|---|---|---|
| Today | `/` | `today/` | `today_notes`, `today_todos` (its Notes card); it reads each app's `apps/<app>/today.py` summary and writes nothing to the apps |
| AutoApply | `/autoapply` | `apps/autoapply` | the database; `apps/autoapply/instance/` (`tsenta_oauth.json`, VAPID key); `apps/autoapply/browser_profiles/` |
| LeadPursuit | `/leadpursuit` | `apps/leadpursuit` | the database; `apps/leadpursuit/instance/` (its daily jobs' and inbox's last run) |
| TailorKit | `/tailorkit` | `apps/tailorkit` | the database; `apps/tailorkit/instance/` (base resume, one folder per run) |
| DreamList | `/dreamlist` | `apps/dreamlist` | the database |

- `app.py`: the one app factory. Each app's `web.py` has an `init_app()`; every table is in the one database (`DATABASE_URL`, Postgres) on one `db` in `core/db.py`. `worker.py` runs the background work in its own process.
- `core/`: code every app may use: the shared `db`, migrations status, and the suite shell every page uses (`core/static/shell.css`: the design tokens and the sidebar / bottom bar, namespaced `--as-*` / `.as-*`; `core/templates/core/macros.html`: `head()`, `sidebar()`, `bottombar()`, `scripts()`), the installable app's manifest and icons (`python -m core.make_icons`), the one service worker at `/sw.js`, web push for every app (`core/push.py`, with the bell in `core/static/push.js`) once-a-day background jobs (`core/daily.py`), one-at-a-time locks and whole-file JSON saves (`core/locks.py`), the Settings switches (`core/settings.py`), the shared tables (`core/models.py`) and the reader for Duet's inbox repo (`core/github_inbox.py`). **An app may import from `core`, never from another app.**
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

## Pictures

```bash
.venv/bin/python tools/readme_images.py          # retake this page's pictures; name some (swipe today) for just those
```

Fills a throwaway preview with made-up data and films it in dark mode with Chrome, on a laptop and a phone screen. Needs Google Chrome and ffmpeg.

## Tests

```bash
.venv/bin/python -m pytest -q -n auto      # the whole suite, in parallel (pytest-xdist; about 45 s on the Mac)
.venv/bin/python -m pytest -q tests/test_settings.py   # just the tests for what you're changing
```

Runs every app's tests (`apps/*/tests`). Each parallel worker gets its own temp folders. The Postgres CI job runs one at a time, since it shares one test database. The root `conftest.py` points every app's instance folder and the Settings file at a temp folder (so "Apply for real" is off), so tests never touch live data. CI runs the same on Python 3.12 with LibreOffice installed.
