# AutoApply

Part of [Ascend](../../README.md): its pages are under `/autoapply`, and setup, `./ascend` and the one `.env` are described in the root README. Paths below are from this folder; run tools and tests from the repo root.

It pulls new-grad job listings, lets you swipe through them, and applies through Tsenta: the jobs you
pick, and (while **Apply for real** is on) the ones an hourly run finds and passes through its rules.

<img src="../../docs/images/swipe.gif" width="300" alt="Swiping a job left to pass and right to apply">

**Stack:** Python · Flask · SQLAlchemy · Playwright · Tsenta's MCP server

**Interesting problems:** a crash-safe apply queue,
description fetching from 8 job sites' feeds with graceful fallback,
selectors matched against captured DOM to survive redeploys.

Triage is per-board card tabs or **Swipe mode** (the landing page - drag or flick a card, or use the
✕/♥ buttons; the arrow keys work with keyboard mode on, under the sliders icon; a small undo button
reverses your last Pass). Either way, "Apply" queues the job - see [Applying](#applying).

Job boards wired up so far:
- **JobRight** (`scrapers/jobright.py`) — scrapes jobright.ai's logged-in
  recommend feed via Playwright (Google SSO login required, see below).
- **Simplify New Grad** (`scrapers/simplify.py`) — reads the structured
  `listings.json` published by
  [SimplifyJobs/New-Grad-Positions](https://github.com/SimplifyJobs/New-Grad-Positions)'s
  bot - no login needed for that part. It has no job-description field
  though, so for each listing the sync reads it with the suite's one reader
  (`core/job_reader.py`, #107): the job site's official feed, found from the
  link (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, Oracle,
  Eightfold), else the posting's page in a throwaway headless Chrome
  (`scrapers/description_fetch.py`), opened only when it's needed. A text that
  is an application form, a cookie notice, a closed posting or a bot check is
  no description, and the log says why (`[description]`). A description already
  captured is never re-fetched on a later sync; one saved before #107 that
  isn't a description is read again while its job is still waiting.
- **Zapply** (`scrapers/zapplyjobs.py`) and **SpeedyApply** (`scrapers/speedyapply.py`) — the
  Markdown tables in their GitHub repos. Browsing only: the hourly run doesn't use them.
- **Tsenta's own feed** (`automation/tsenta_mcp.py`) — read only by the hourly run; it has no tab.
  The target titles go out as two searches of 20 (`filters.SEARCH_QUERIES`): Tsenta refuses a
  search of more than 36 terms with TEMPORARILY_UNAVAILABLE.

A sync pulls only postings under 24 hours old (`scrapers/common.py`).

## First run: logging in

Both jobright.ai and tsenta.com sit behind Google SSO, which can't be driven
headlessly. The first time you click **Sync Jobs** (or **Apply** on a card), a
real Chrome window will pop up on your machine — log in with Google in that
window like normal. The session is saved to `browser_profiles/jobright/` (or
`browser_profiles/tsenta/`) and reused headlessly on every run after that. If
a saved session ever expires, the same headed-login flow kicks in again
automatically.

## If jobright.ai or tsenta.com selectors ever drift

`scrapers/jobright.py` and `automation/tsenta.py` are matched against real
captured DOM (not guessed), using stable class-name/id prefixes rather than
full hashed values so a redeploy that only changes hashes shouldn't break
them. If a redeploy changes actual markup/labels and something stops
working: every Playwright call in both files (and in `automation/browser.py`)
runs through `dump_debug_snapshot()`, which writes an HTML + screenshot pair
to `debug/` at each step - `debug/jobright_*.png` / `debug/tsenta_*.png` show
exactly what the browser saw, so a fix can be aimed rather than guessed.
`scrapers/simplify.py` has no such fragility - it's just JSON.

## Applying

Clicking Apply (or swiping right) doesn't drive tsenta inline - it just marks
the job `queued` and returns immediately. A single background thread
(`automation/tasks.start_apply_worker`) drains that queue oldest-first, one
job at a time, since tsenta automation can only safely run one browser
session against its profile at once. If the app gets killed or restarts
mid-apply, any job stuck `applying` at startup is flagged `apply_failed`
with an explanatory message rather than silently retried - it's not safe to
guess whether tsenta actually got the submission before the crash, so it's
left for you to check tsenta and hit Retry if needed.


## Applying through Tsenta's MCP

With **Apply for real** on in the suite's Settings (off by default; it replaced `DRY_RUN` in Phase 7, #52)
and a Tsenta sign-in stored, the apply queue and the hourly run apply through Tsenta's MCP server
(`automation/tsenta_mcp.py`). While it's off, the jobs you pick still go out, through the browser flow
(`automation/tsenta.py`), and the hourly run only reports. Sign in once, on the Mac, from the repo root:

```bash
.venv/bin/python apps/autoapply/tools/tsenta_login.py          # opens your browser; approve once
.venv/bin/python apps/autoapply/tools/tsenta_login.py --check  # tests it without a browser (read-only)
```

Tsenta has no static API key, so this is an OAuth sign-in: the tokens are saved in
`instance/tsenta_oauth.json` (git-ignored, owner-only) and refresh by themselves. If the
refresh token is ever revoked, the scheduler says to run the command above instead of
waiting for a browser. `TSENTA_MCP_TOKEN` (a raw bearer token) is only a short-lived
override for quick tests. The automated tests run against fake servers and never contact Tsenta.

### The hourly run

`automation/auto_apply_schedule.py` is the clock (hourly, 6am-11pm New York, Monday to Friday; a run missed while
the Mac slept happens late, never not at all) and `automation/auto_apply_run.py` is one pass: every source's postings newest first (best match breaks ties); the rules in `automation/filters.py`; at most 10
applications per run and 60 per day; never twice to the same job, and at most one application per company per New York day; none to a company for 14 days after it sends a rejection email (read from Tsenta's inbox each run, skip category `recent-rejection`); one push per run. Two passes can't
overlap (a lock shared with the manual tool). Every candidate and why it passed or was skipped is kept
for 14 days at **/autoapply/history/auto/runs**. A manual pass: `.venv/bin/python apps/autoapply/tools/auto_apply_run.py`.

Every 5 minutes, at any hour, the worker also re-reads the applications that need you or are still being sent, so one
answered in Tsenta leaves **Needs you**; a run's page and totals show where its applications stand now. It only
reads, and makes no call while nothing is waiting.

Live or dry run is **Apply for real** in the suite's Settings (`/settings`, kept in `instance/settings.json`),
read on every run, so it changes with no restart; Settings and Today show it. While it's off, the hourly pass
doesn't scrape Simplify and JobRight (#72); the Sync Jobs buttons and a manual pass still do. The hourly run and the
sending of the jobs you pick each have their own switch there too.

### Daily reports

**Daily reports** (a link on Auto History and Hourly runs, at **/autoapply/history/auto/reports**) are PDFs of one
New York day of hourly runs (`automation/daily_report.py`): totals, a pie chart of how each job ended (applied, or the
reason it was skipped), the companies applied to, the companies skipped for a rejection email in the last 14 days
(with the dates), and every other skipped company grouped by reason. Each job counts once a day: an application wins
over any skip, otherwise the last reason counts, "too old" only when there was no other.
The PDF is printed by the Chrome that Playwright drives. Since the run details are kept 14 days, the worker saves
each day's report at 9:45 PM, ready by 10, covering the runs up to then (the 10 and 11 PM runs are only in Hourly runs) (`instance/daily_reports/`, a PDF and a summary JSON per day; the
**Daily report** switch in Settings), and catches up on days missed within those 14 days; today's report so far is
made on request and not kept.

## Pushes

AutoApply pushes after each hourly run, and once when the daily cap is reached.
Since Phase 7 (#79) it has no reminder of its own: the suite sends
one push at 10 AM New York time, Monday to Friday, with what's waiting across the apps, jobs to
swipe included (`today/__init__.py`, the "10 AM daily summary" switch in
Settings). The bell is on the Settings page (hidden on `localhost`, where
the service worker doesn't register). Tapping it asks for notification permission and subscribes;
`core/push.py` self-generates a VAPID keypair the first time it's
needed (`instance/vapid_private.pem`, gitignored) - no third-party push
provider account required.

One thing that isn't optional: Apple's web push service rejects the VAPID
contact claim if it looks fake (`mailto:...@localhost`) with a
`403 BadJwtToken` error, so notifications need a real contact set via the
`VAPID_CONTACT_EMAIL` env var (`mailto:you@example.com`) to actually reach
an iPhone - Chrome/FCM doesn't care, Apple does. `./ascend` writes a fixed value into
the launchd plists (alongside `TZ`); to change it, edit it in that script. Anything run by
hand doesn't have it unless you `export` it first, and falls back to a placeholder Apple rejects.

On iOS specifically, push only works from an installed home-screen PWA
(Safari tab push doesn't support it, iOS 16.4+ only) served over real HTTPS
- Tailscale, not `localhost`.

## Data model

`Job` (`models.py`) maps a shared posting and AutoApply's application for it as one object (`job_postings` and
`applications` with channel `auto`, in `core/models.py`). `status` drives everything:
- `new` / `queued` / `applying` / `apply_failed` → shown on the source's tab
- `passed` / `applied` / `apply_failed` / `needs_review` → shown on `/autoapply/history`

`auto_apply_runs` and `auto_apply_decisions` hold each hourly run and what it decided about every job.
Push subscriptions are the suite's (`core/push.py`).

## Adding another job board later

1. Add a scraper module under `scrapers/` with a `sync_jobs(app)` function
   that upserts `Job` rows with a new `source` value (see `scrapers/jobright.py`).
2. Register it in `scrapers/__init__.py`'s `SOURCES` dict — it automatically
   gets a nav tab, sync button, and its own locked background worker.

## On the phone, and in the background

Both are the suite's now: the root README covers `./ascend`, and `tailscale serve --bg 8000` shares the one
port. The Mac must be awake and online; the launchd agents hold off sleep on AC power (`caffeinate -s`),
but a closed lid still sleeps it.
