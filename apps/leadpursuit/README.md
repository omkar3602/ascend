> **Now part of Ascend** (Phase 1, Nov 2026): this app is LeadPursuit, served at `/leads` by the one app in the repo root. Start it with `./ascend` from the repo root and keep secrets in the root `.env`; run tools and tests from the repo root. Sections below about `./emailsender`, its own venv, port 8001 and URL_PREFIX describe the setup before the merge.

# Lead Tracker

A small local Flask app for tracking the people in your job search -
recruiters, founders and engineers you reach out to, and the ones who reach
out to you.

Every lead is a person at a company, kept on a kanban **Leads** board by
stage, with how you're in touch (**via** LinkedIn, email, or both), who
started it, a follow-up date, and a dated history of messages and notes.
Everything is updated by hand - the app doesn't send, read, or write
anything for you, and there's no AI or external account involved.

Standalone from auto-apply: own venv, own SQLite database, own port, own
launchd service. Flask + Jinja + vanilla JS, dark Linear-style theme, built to
work on a phone.

## Setup

**Python 3.12 from Homebrew** (auto-apply uses the Xcode system Python; this
app keeps its own venv).

```bash
brew install python@3.12          # once
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env               # set SECRET_KEY to any long random string
```

Optional in `.env`: `FOLLOW_UP_AFTER_DAYS` (default 7).

## Run

```bash
.venv/bin/python app.py      # http://localhost:8001 - opens on the Leads board
```

Or as a background service that survives screen lock and logout:

```bash
./emailsender start          # installs a launchd agent, wraps the app in caffeinate -s
./emailsender status         # pid, HTTP health, phone URL
./emailsender logs
./emailsender restart        # picks up code and .env changes
./emailsender stop
```

`restart` does **not** re-read `PORT`/`TZ`/`URL_PREFIX` from the plist
(`launchctl kickstart -k` reuses the loaded job). Those need `stop` then
`start`.

## Phone access (Tailscale)

auto-apply already owns the root of your tailnet URL (port 8000). This app
mounts under a path on the same hostname:

```bash
./emailsender serve          # = tailscale serve --bg --set-path=/leads 8001
```

Then open `https://<your-mac>.<tailnet>.ts.net/leads` on your phone. The
service runs with `URL_PREFIX=/leads` so every link carries the prefix; the
middleware in `app.py` accepts requests whether or not Serve strips `/leads`.
If links on the phone drop the prefix, the service was started without
`URL_PREFIX` - `./emailsender stop && ./emailsender start`.

The Mac must be awake and online (the launchd agent's `caffeinate -s` covers
the plugged-in case; a closed lid still sleeps it). Nothing is public - only
devices on your tailnet can reach the URL.

## How it works

The navbar is **Leads · Find**. On a phone it becomes a bottom tab bar.

### Leads board

Stages are stored on each lead and changed by hand (`routes/leads.py`,
`models.STAGES`): **To reach out → Contacted → Follow up → Replied →
Interviewing → Closed**. Change one by dragging the card to another column
(desktop), with the dropdown on the card (phone), or from the lead itself.
Every stage change is logged.

A company with nobody on file yet sits under To reach out as a dashed
company card - *Add a person* (name, email and/or LinkedIn) turns it into a
lead, or *Not interested* removes it.

Tap a name to open the lead in a side drawer:

- **Log it** - "You messaged them", "They messaged you", or a note, with
  where (LinkedIn / email) and the date. Messaging them moves a lead from To
  reach out or Follow up to **Contacted** and sets a follow-up date
  `FOLLOW_UP_AFTER_DAYS` out; their message moves it to **Replied**. A lead
  is never moved backwards (logging an email to someone you're interviewing
  with leaves them in Interviewing).
- **History** - every message, note, and stage change, newest first. Any
  entry's date (and text) can be edited, or the entry removed.
- **Edit details** - name, title, email, LinkedIn, via, who started it,
  follow-up date; or delete the lead.

The follow-up date is always one week (`FOLLOW_UP_AFTER_DAYS`) after your
most recent message to them, recalculated whenever the history changes -
logging, re-dating or removing an entry. If a lead moved to Follow up on its
own and a change makes it not due yet, it goes back to Contacted (one you
moved by hand stays). On that date a lead still under Contacted moves to **Follow
up** on its own, with a line in its history (`services/follow_ups.py`). The
open board checks every 20 seconds (and when you come back to the tab) and
swaps in the changed columns without reloading the page. It waits if you're
mid-drag, typing in a card, or have a lead open. Dragging a card or changing
its stage also updates in place.

*Add a lead* takes a company and optionally a person, via, who started it, a
stage, and a note. "They reached out" logs their first message and starts
the lead under Replied unless you pick another stage.

### Find startups

`/startups` lists Y Combinator companies currently marked as hiring, from the
community mirror of YC's directory (`yc-oss.github.io`, no key; cached for 12
hours in `instance/yc_hiring.json`). Filter by US / remote / anywhere, team
size, batch year, and keywords. *Add to leads* creates the company (website
and YC jobs page attached) as a company card under **To reach out**.

### Import

`/import` takes a `.xlsx`/`.csv` upload or pasted rows. Columns: **Company**
(required), **Opening title**, **Opening link**, **Recruiter name**,
**Recruiter title**, **Recruiter email**, **Recruiter LinkedIn** (all optional).
Headers are matched loosely. A row with no email is still added (by LinkedIn
link or name); a row with no person at all adds just the company and its opening.
An invalid email or a non-LinkedIn link skips that row. A LinkedIn search link
keeps its `?keywords=` part. The opening (title and/or link) is saved as a role on
the company page and shown on each lead of that company. An older sheet whose
"Posting" column holds role names instead of links still works: they become the
opening title and "Role" is read as the recruiter's title. A preview shows
what will be added before anything is written; *Add to leads* creates the
companies, their roles, and the people (under To reach out). Re-importing the
same people reuses the existing rows.

### Company page

Reached from any company name. The people there by stage (live, like the
board; names open the same drawer), recent activity across them, and a
sidebar with About (editable), Roles (add one by hand), and History
(imports, merging two records that turned out to be the same company).

## Data

`instance/` holds everything local (gitignored): `emailsender.db` (SQLite,
WAL) and the YC cache.

Tables: `companies`, `contacts` (the leads), `lead_activities` (each lead's
history), `job_openings` (roles), `search_runs` (how a set of people arrived
- an import or "added by hand"; the name is historical).

At startup `db.create_all()` creates missing tables, then `db_upgrade.py`
brings an older database up to date. It's safe to run repeatedly. Backups
from before each big change are in `../_backups/`.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

No network and an isolated temporary database: the board, stages, logging,
history editing and follow-ups, the database upgrades, Find startups
filtering, spreadsheet parsing and import, and every page rendering.
