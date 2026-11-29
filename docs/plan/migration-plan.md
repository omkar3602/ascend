# Migration plan

Stay on Flask. All three apps are already Flask with the same patterns, so the migration merges the three repos, plus DreamList once it exists, into one Flask app rather than rewriting anything. Read from auto-apply `bce7cd2`, leads-tracker `9073cb0` and resume-tailor `285d3bb`.

Written before the merge. Each ticked item describes what was built at the time; "(Since …)" notes say what has changed. `README.md` describes the suite as it is now.

**Final names:**

| App | Name in the plan | Before the merge |
| --- | --- | --- |
| AutoApply | `autoapply`, `./autoapply` | auto-apply |
| LeadPursuit | `leadpursuit`, `./leadpursuit` | leads-tracker (script `./emailsender`) |
| DreamList | `dreamlist`, `./dreamlist` | new |
| TailorKit | `tailorkit`, `./tailorkit` | resume-tailor (script `./resumetailor`) |

(As built: one repo, `ascend`, and one script, `./ascend`, for all four.) DreamList starts after Phase 1, directly as `apps/dreamlist`, still separate from AutoApply's code and tables. TailorKit's two tabs, Resume and Reachout, are one app and move together as `apps/tailorkit`.

## The three repos before the merge

Before Phase 1 the three apps ran as a suite on one Tailscale hostname: auto-apply at `/`, leads-tracker at `/leads`, resume-tailor at `/resume`. They shared a stack and habits, but no code or data.

|  | auto-apply | leads-tracker | resume-tailor |
| --- | --- | --- | --- |
| Does | Pulls listings, swipe triage, hourly auto-apply through Tsenta | Lead CRM: kanban by stage, history, follow-ups, import, YC startup finder | Tailors your base resume to a job, one-page PDF and .docx |
| Python, excluding tests | 5,245 lines | 2,081 lines | 1,353 lines |
| Tests | 569 | 62 | 38 |
| Storage | SQLite `jobs.db` (WAL): jobs, runs, decisions, push subscriptions | SQLite `emailsender.db` (WAL): companies, contacts, lead\_activities, job\_openings, search\_runs | No database: JSON and PDF files per run in `instance/outputs/<id>/` |
| Schema changes | `db_upgrade.py` adds columns by hand | Flask-Migrate initialised but no `migrations/` folder; `db_upgrade.py` does the work | None |
| Background work | 4 threads in the web process: apply worker, reminder, hourly scheduler, Tsenta MCP loop | None; follow-ups advance when a page loads (`follow_ups.advance_due()`) | 1 thread per tailoring run |
| Outside services | Tsenta MCP (OAuth), JobRight (Playwright, Google login), Simplify JSON, web push | yc-oss mirror of YC's directory | Azure OpenAI, LibreOffice |
| Runtime | Homebrew Python 3.12; `./autoapply`; port 8000 | Homebrew Python 3.12; `./emailsender`; port 8001 | Homebrew Python 3.12; `./resumetailor`; port 8002 |

**Where they overlap (what the merge removes):**

- Companies twice: `Job.company` is free text in auto-apply; leads-tracker has a `companies` table keyed on a normalised name.
- Job postings twice: auto-apply's `Job` and leads-tracker's `JobOpening`.
- ATS detection twice: `job_boards.py` and `ats_boards.py`.
- The base resume is copied between apps, and resume-tailor's README says replacing one doesn't replace the other.
- Three near-identical launchd scripts, each with the same `kickstart -k` caveat, and the same SQLite WAL pragma code in two `db.py` files.

## Flask or Django

Stay on Flask. The repos make the case more strongly than before: three working apps, 669 tests and one shared style (app factory, blueprints, Flask-SQLAlchemy, Jinja with vanilla JS, launchd). Django would mean rewriting all three to get features Flask already has as extensions, one of which (Flask-Migrate) is already installed.

| The suite needs | Flask path | Django path |
| --- | --- | --- |
| Migrations | Flask-Migrate, already initialised in leads-tracker | Built in |
| Login (item 4) | Authlib for Google sign-in plus Flask-Login | Built-in auth plus django-allauth |
| Admin screens | Your own History and company pages, or Flask-Admin | Built-in admin, the strongest reason to switch |
| Background jobs | Your poll-loop clock, moved into a worker process | Django 6's task framework, or Celery |
| What you keep | Every model, route, template and test across 8,679 lines | Models, queries, routes and tests rewritten in all three apps |

**Most of the code doesn't care about the framework anyway:** the Tsenta client, filters, scrapers, resume tailoring, document fitting and lead logic are plain Python. A switch would rewrite only the web and ORM layer, which is the part that already works.

**When to revisit:** if item 4 grows into a multi-user product that needs roles, permissions and an admin back office, Django's admin pays off. If the front end becomes a React or mobile app over a JSON API, FastAPI is the likelier move.

## Plan of action

Each phase leaves every app working. Make schema and service changes outside auto-apply's 6 AM to 11 PM window, or while "Apply for real" is off in Settings (`DRY_RUN=true` until #52).

**Phase 0: Safety net (1 day)**

- [x] Back up all three `instance/` folders, resume-tailor's `.env` (the only one; auto-apply and leads-tracker have none), and `browser_profiles/`
- [x] Add GitHub Actions running pytest in each repo (669 tests: auto-apply 569, leads-tracker 62, resume-tailor 38)
- [x] Move auto-apply from Xcode's system Python to Homebrew Python 3.12, like the other two, and confirm its tests pass (already done on Oct 8; Phase 0 confirmed it with a fresh install)

Done when: all three repos are green in CI on Python 3.12.

**Phase 1: One repo, three apps unchanged (2 to 3 days)**

- [x] Create `ascend/`; move auto-apply to `apps/autoapply`, leads-tracker to `apps/leadpursuit`, resume-tailor to `apps/tailorkit` plus a new, empty `apps/dreamlist`, keeping git history with `git subtree` or `git filter-repo` (done with `git filter-repo --to-subdirectory-filter`, so `git log apps/<app>/<file>` shows the full history)
- [x] One app factory registers every blueprint at today's paths (`/`, `/leads`, `/resume`, and `/dream` once DreamList exists), so phone bookmarks and the installed PWA keep working; leads-tracker's `URL_PREFIX` handling is no longer needed
- [x] Keep both SQLite files through Flask-SQLAlchemy binds, and resume-tailor's file folders as they are
- [x] One `.env`, one launchd script, one port; remove the `/leads`, `/resume` and `/dream` Tailscale Serve paths (root `.env`, `./ascend`, port 8000; cut over on Nov 26 per `docs/runbooks/phase-1-cutover.md`; there was never a `/dream` path)

Done when: 669 tests pass in one repo and all three apps answer on one port.

**Phase 1b: One mobile app (2 to 3 days)** ✅ Done Nov 26

Today AutoApply and LeadPursuit work well on a phone, TailorKit only partly, and only AutoApply can be installed. The merged app should be one installable app with one way to move around.

| App | On a phone today |
| --- | --- |
| AutoApply | Installable (manifest, service worker, icons), push reminders, touch swipe, checked at 360 and 390 px, History table scrolls sideways |
| LeadPursuit | 9 breakpoints, bottom tab bar, stage dropdown instead of drag; not installable, no push |
| TailorKit | One breakpoint (single column under 860 px), 16 px inputs; PDF preview in an iframe that iPhone Safari handles poorly, Library table doesn't scroll sideways, not installable |
| DreamList | New; copies LeadPursuit's board, so phone-ready from the start |

- [x] Add Today, the suite home, at `/` (mockups `phone-today-*` and `laptop-today-*`; colors and fonts from `docs/design/tokens.md`). `/` stops redirecting to AutoApply's `/swipe`; every AutoApply page keeps its path. Today reads from more than one app, so it lives in the root app, not in `apps/`. Each app exposes what Today shows through a small function in its own package, and apps still never import each other. Per the mockups, Today has one card per app: LeadPursuit (new leads to review, follow-ups due today, replies this week), DreamList (new openings at your targets; how many roles are saved, tailoring and applied by hand), TailorKit (start a tailored resume or a reachout; the last resume tailored) and AutoApply (applied today out of the daily cap, last and next run). On laptops it adds an Up next list (follow-ups, roles to tailor and apply, Tsenta questions waiting on you), each row linking to its app. DreamList's card fills in once DreamList exists (Phase 5)
- [x] Move AutoApply's manifest and service worker into the shared `base.html`; it is already served from `/sw.js`, so it covers the whole suite. Rename the installed app to Ascend (now core's: `core/static/manifest.json` named Ascend, icons drawn from the logo by `python -m core.make_icons`, and one service worker at `/sw.js` that caches only the icons, so a CSS change is never stuck behind a stale cache)
- [x] One way to move around, with five items in this order: Today, LeadPursuit, DreamList, TailorKit, AutoApply. On phones it's LeadPursuit's bottom tab bar; on laptops, a left sidebar with the Ascend logo. Until DreamList is built (Phase 5), its item links to a placeholder page at `/dream`, served from `apps/dreamlist`, that says it's coming. Keep each app's own tabs (TailorKit's Resume and Reachout) at the top, and no third layer
  (done: every page of every app has the sidebar and bottom bar from `core/templates/core/macros.html`; the shell CSS is namespaced (`--as-*`, `.as-*`) so it never clashes with an app's own; AutoApply's pages force the light theme and LeadPursuit's and TailorKit's the dark one, so the shell matches each app; LeadPursuit's phone tabs moved from the bottom to the top)
- [x] Reuse AutoApply's web push for LeadPursuit follow-ups and DreamList nudges, with one subscription per device (push is core's now, `core/push.py`, same table in jobs.db and the same VAPID key; LeadPursuit sends a 9 AM "N follow-ups due today" push through `core/daily.py`; the bell is on Today and in AutoApply's header. DreamList's nudge arrives with red 2, when there is a DreamList to nudge about) (Since Phase 7: one 10 AM summary replaced the morning pushes, nudges included, #79; subscriptions are in Postgres; the bell is on Settings, #52)
- [x] TailorKit on phones: replace the PDF iframe with a page image or an Open PDF button, and wrap tables so they scroll sideways (an Open PDF button that opens the phone's own viewer; Download PDF and Word stay at the top)
- [x] Check every page at 360 and 390 px wide, as AutoApply's were, with no sideways page scroll (19 pages at 360 and 390 px in both themes and at 1440 px, on copies of the live data: none scroll sideways. Fixed on the way: AutoApply's history tables now scroll inside their box at every width, and the phone swipe deck leaves room for the bottom bar)

Done when: Ascend installs once from the Tailscale HTTPS address, Today opens at `/`, Today and all four apps (DreamList as its placeholder page until Phase 5) are reachable from the bottom bar (phone) and sidebar (laptop), and a tailored resume can be previewed and downloaded on an iPhone.

Met on Nov 26: deployed at 7:41 PM; Ascend installed on Omkar's iPhone from the Tailscale address with notifications on (a test push arrived), Today opens at `/`, every app is reachable from the bottom bar and sidebar, and a tailored resume was downloaded on the iPhone.

**Phase 1c: One look (added Nov 26)** ✅ Done Nov 26

Phase 1b gave every page the same frame (sidebar, bottom bar, logo, installed app), but inside it each app still has its own look: AutoApply is light, LeadPursuit and TailorKit are dark, and only Today and the DreamList placeholder use the design tokens. Discover was built in LeadPursuit's style, not its mockup. This phase puts every page on `docs/design/tokens.md` and the mockups, with no new features, before red 2, so DreamList (which copies LeadPursuit's board) is built once in the final look.

- [x] One stylesheet base on the tokens (`--as-*` in `core/static/shell.css`; the base is `core/static/base.css`, plus error and success colours added to the tokens): fonts, colours, cards, buttons, tables, forms and flashes that every app's pages use, in light ("Original") and dark ("Midnight") following the system; each app's own CSS keeps only what is specific to it
- [x] AutoApply on the tokens: swipe, the source tabs, History, Auto History and runs (mockups `phone-autoapply-*`, `laptop-autoapply-*`) (the runs page follows the mockup's layout with existing data only: no Pause or Run now, and no never-apply card until red 1)
- [x] LeadPursuit on the tokens: the board, lead and company pages, Find startups and Import (both since removed, #42 and #36), and Discover matched to its mockups (`phone-discover-*`, `laptop-discover-*`) (its own variables point at the tokens, generic rules moved to `core/static/base.css`; Discover is a table on laptops and a card per lead on phones, as in the mockups, keeping the plan's checkboxes and LeadPursuit's own tabs)
- [x] TailorKit on the tokens: Tailor, a tailored resume, and Base resume (on `core/static/base.css`, following the system's light or dark)
- [x] Drop the per-app theme forcing (`as-theme-light` / `as-theme-dark`): every page follows the system's light or dark setting
- [x] Check every page at 360, 390 and 1440 px in both themes, with no sideways page scroll, as in Phase 1b (all 19 pages, 114 checks, on copies of the live data)

Done when: every page of every app uses the tokens in both themes and matches its mockup where one exists, with no new features and every test passing.

**Phase 1d: Names in the URLs, and small fixes (added Nov 26)** ✅ Done Nov 26

Each app's address matches its name, and four small changes Omkar asked for after using the suite. No new features beyond these.

| App | Today | After Phase 1d |
| --- | --- | --- |
| Today (the suite home) | `/` | `/` (unchanged) |
| AutoApply | `/swipe`, `/jobs/…`, `/history/…`, `/settings` (Today took `/` in Phase 1b) | `/autoapply/swipe`, `/autoapply/jobs/…`, `/autoapply/history/…`, `/autoapply/settings` |
| LeadPursuit | `/leads/…` | `/leadpursuit/…` |
| DreamList | `/dream` (placeholder) | `/dreamlist` |
| TailorKit | `/resume/…` (Resume tab) | `/tailorkit/resume/…`, and `/tailorkit/reachout` once red 3 builds Reachout |

- [x] Move every app to its new prefix: blueprints, `url_for` targets, each app's static files (`/autoapply/static`, `/leadpursuit/static`, `/tailorkit/static`), the paths AutoApply's JavaScript calls directly (`/settings`, `/jobs/…`), the nav, Today's links and the push notification links (`/autoapply/swipe`, `/autoapply/history/auto/runs/<id>`, `/leadpursuit`). Shared paths stay put: `/` (Today), `/sw.js`, `/core/static/…` and `/push/…`
- [x] Permanent redirects (301) from every old path to its new one (`/swipe` → `/autoapply/swipe`, `/leads/…` → `/leadpursuit/…`, `/dream` → `/dreamlist`, `/resume/…` → `/tailorkit/resume/…`, with the rest of the path and the query string kept), so bookmarks, the installed app and links in past notifications keep working
- [x] TailorKit: a back button on the PDF viewer. Open PDF goes to a TailorKit page that shows the resume with "← Back to resume" at the top (back to that tailored resume), instead of a bare PDF in a new tab with no way back, which matters most in the installed app on an iPhone
- [x] A light / dark toggle, shown only on Today, at the top right next to the bell. Until it's used, every page follows the system; once set, the choice is remembered on that device and applies to every page (an `as-theme-light` / `as-theme-dark` class on `<html>`, set before the page draws so it never flashes the wrong theme) (Since #52 it's on Settings)
- [x] AutoApply: remove the bell from AutoApply's header; reminders are turned on and off from Today's bell. Keep the gear (keyboard mode and swipe sources), which stays on the swipe screen only (Since #52: the bell is on Settings, and the gear is a sliders icon)
- [x] Tests for the new paths and every redirect, the theme toggle and the PDF back button; check every page again at 360, 390 and 1440 px in both themes

Done when: every app answers at its new prefix, every old path redirects to the same page, the theme toggle on Today switches every page and is remembered, the PDF viewer has a working back button on the iPhone, and AutoApply's header has the gear (on swipe) but no bell. 

Met on Nov 26: deployed at 9:36 PM; Omkar checked on the iPhone that old bookmarks redirect, the light/dark toggle on Today switches every page and is remembered, and Open PDF shows the resume with a working Back to resume. The PDF viewer shows the resume as page images, so it works in the installed app.

**Phase 2: Real migrations (1 day)**

- [x] Create `migrations/` with Flask-Migrate; baseline each database, and `stamp` the live ones (one multi-database chain, revision `0001_baseline`; a stamped copy of each live database matched the models with 0 differences; both live databases stamped on Nov 26 at 6:20 PM after a backup, per `docs/runbooks/phase-2-stamp.md`)
- [x] Delete both `db_upgrade.py` files; every later model change ships as a migration. The app no longer creates or changes tables at startup; it logs a warning when a database is behind, and live changes run through `./ascend migrate`, which backs up both databases first (since Phase 3, the one Postgres database). A test fails if a model changes without a migration

Done when: `flask db upgrade` builds both schemas on a fresh machine.

**Phase 3: Shared core and Postgres (1 to 2 weeks)** (done Nov 27: PR #22 merged, live on Postgres 17 since Nov 27 per `docs/runbooks/phase-3-postgres.md`)

- [x] Run Postgres locally and copy both SQLite databases into it with a one-off script (`tools/copy_to_one_database.py`: one transaction, every count checked, runs once; tested on copies of the live files into Postgres 16 and SQLite on Nov 27, every count matched. The live copy is step 3 of the runbook, after Omkar installs Postgres 17)
- [x] `core.Company` from leads-tracker's `companies` and its normalised-name dedupe; backfill auto-apply jobs to it by company name (on the live copies: 2 of AutoApply's names matched a LeadPursuit company, 1,738 became new companies kept off the leads board by a new `on_leads_board` flag; the copy's report lists likely duplicates to merge by hand)
- [x] `core.JobPosting` merging auto-apply's `Job` posting fields and leads-tracker's `JobOpening`; one ATS detector (`core/ats.py`) replacing `job_boards.py` and `ats_boards.py`
- [x] `core.Application` with a `channel` column (auto or manual): auto rows carry auto-apply's apply state and Tsenta ids, and manual rows carry the red 2 board's stages. AutoApply's `Job` maps a posting and its auto application as one object, so its code and job ids are unchanged, and its queries never see another app's postings
- [x] One base resume and a `ResumeVersion` row per resume-tailor run (the PDF and .docx stay as files). The base resume was already one copy (leads-tracker's was removed Nov 20); each TailorKit run now writes its row, linked to its company

How it's built: one database for the whole suite (`DATABASE_URL`, no default, so the service never starts on an empty one), one migration chain from `0003_one_database`, text columns fed by outside data unbounded (Postgres enforces lengths SQLite didn't), `./ascend migrate` backs up with `pg_dump`. CI runs every test on SQLite and on Postgres.

Done when: one company page shows its leads, openings, tailored resumes and applications. (Met in `tests/test_company_page.py`: LeadPursuit's company page lists the people, every posting, the applications sent from either lane and the tailored resumes, with links to and from AutoApply's job page and TailorKit's run page. In the live data no company has all four yet; Amazon and Bedrock Robotics have a lead and AutoApply applications but no tailored resume. Confirmed live by Omkar on Nov 27 after the deploy.)

**Phase 4: Background work out of the web process (2 to 3 days)** (done Nov 27: PR #24 merged, live as two agents, `com.ascend.server` and `com.ascend.worker`)

- [x] A `worker` entry point and second launchd agent run the apply worker, reminder, hourly scheduler, Tsenta loop and resume-tailoring jobs (`worker.py`, agent `com.ascend.worker`; LeadPursuit's 9 AM reminder too. The website starts no background work. `./ascend` starts, stops and restarts both, `./ascend restart web` only the website, and both always got the same DRY_RUN) (Since Phase 7: the reminders became the 10 AM summary, #79, and Apply for real in Settings replaced DRY_RUN, #52)
- [x] Keep the queue as database rows (auto-apply's `queued` status, resume-tailor's job records); no Redis yet (TailorKit's records are the Phase 3 `resume_versions` rows: the website queues a run, two runners in the worker claim them oldest first)
- [x] Keep the poll-loop clock, which already survives the Mac sleeping

Done when: restarting the website doesn't interrupt an apply pass or a tailoring run. (Met in `tests/test_worker.py`: a run in progress finishes while a new website app starts, and a website start leaves running runs and in-flight applies alone. A worker restart puts a half-done run back in the queue and still flags an in-flight apply for a look, never resending it. On the Mac, Nov 27, Omkar checked all three: status shows web and worker, a tailoring run and an hourly pass each finished through `./ascend restart web`.)

**Phase 4b: Automatic lead intake from Claude Duet (after the merge; 1 to 2 days)** (done Nov 27: PR #32 merged, live per `docs/runbooks/phase-4b-inbox.md`)

Until then, the manual .xlsx import. Now Duet drops each day's file into a private GitHub repo and the suite's worker picks it up. Duet can't reach the Mac, but the Mac can reach GitHub, so nothing on your laptop is exposed.

- [x] Confirm the Duet task can push to a GitHub repo; if not, use the fallback below (Nov 27: Duet committed a test file to the private `omkar3602/leads-inbox`, as Omkar; 5 rows with exactly the 7 keys, 4 with real `/in/` LinkedIn profile links, none made up; the inbox code read it from GitHub into a throwaway database's Discover queue, and a second check added nothing. Duet says the daily task can run with no approval from Omkar; the first real day, the Done when below, shows it)
- [x] Create a private `leads-inbox` repo (renamed `ascend-inbox`, with `inbox/` renamed `leads/`, in Phase 7, #81); the Duet task ends by saving `inbox/YYYY-MM-DD.json` with the 7 import columns, LinkedIn links included (Omkar: runbook steps 1 and 3, with the text for the end of the Duet task. The file is a JSON list of objects keyed by the 7 column headers; an .xlsx with the same columns works too)
- [x] Add a worker job (hourly at first; once a day since Phase 7, at 10 AM in #41 and 9:55 AM since #79) that lists new files in `inbox/`, runs them through the existing import code, and records each imported file so nothing imports twice (`apps/leadpursuit/services/inbox.py`, `core.daily.DailyJob`; each file by path and git sha in `inbox_files`, migration `0006_inbox_files`; a rewritten file imports again and adds only new rows; a file it can't read gets one push and stays flagged on Discover until fixed)
- [x] Send imported rows to LeadPursuit's Discover review queue (yellow 1), not straight onto the board (under the file's day; a push said how many are waiting, and since #79 the 10 AM summary does; Discover shows the last check)
- [x] Store a fine-grained GitHub token, read-only for that one repo, in `.env` (Omkar: runbook step 4, `LEADS_INBOX_REPO` and `LEADS_INBOX_TOKEN`; the check is off until both are set)
- [x] Keep `/import` as the manual fallback (since #36 it's Discover's Import a list)

Fallback: expose only `/api/import` over Tailscale Funnel with a secret token, and have Duet send the file there. This makes one endpoint on your Mac public.

Done when: a day's Duet file appears in the Discover queue within an hour of Duet finishing, with no download or upload by you. (Met Nov 27: Duet's `inbox/2026-11-27.json` came into Discover as 7 rows for review, with the push to the phone, and Omkar confirmed it. Met in `apps/leadpursuit/tests/test_inbox.py` too.)

**Phase 5: Build plan features**

Done Nov 27: yellow 1 (Nov 26), red 2 and red 1 (PRs #26, #27), red 3 with Omkar's prompt (PR #29). Item 4 isn't part of this box.

- [x] Yellow 1, red 2, red 1, red 3 (Build plan tab). All four start right after Phase 1, inside ascend/, and can run alongside Phases 1b to 4: yellow 1 in LeadPursuit, red 1 and red 2 in DreamList, red 3 in TailorKit. Order agreed Nov 26: yellow 1 (done), then Phase 1c (one look, done), then Phase 1d (names in the URLs and small fixes), then red 2, red 1 and red 3. Red 3 needs the Instagram prompt from Omkar (in `docs/inputs/`) and the `prompts/tailor.md` fix first; it can move earlier if the prompt arrives sooner
- Yellow 1 (Discover) was built after Phase 2, on Nov 26: two new tables in migration `0002_discover`. Decided: the plan as written, so `/import` reads only the first sheet of the daily file (the newest day) and dates it today, with the date changeable in the preview (since #36 there's no preview; the panel has a day picker). Re-uploading a day's file adds only new rows

**Phase 6: Login and BYOK**

- [ ] Only after the testing gate in the Build plan tab passes

**Phase 7: Fixes from daily use (added Nov 27)**

The bug fixes, small changes and prompt tweaks found while using the suite day to day. It has no end date, and it runs alongside the other phases rather than after them.

The items live in the repo's GitHub issues, not in this plan: [github.com/omkar3602/ascend/issues](https://github.com/omkar3602/ascend/issues), labelled `phase-7`. One branch and one PR per issue, and the PR closes its issue ("Fixes #n"). Each issue says what "done" means, and the full test suite passes before its PR, as for every phase. Anything that grows into a new feature gets its own entry in the build plan.

## Risks in these repos

| Risk | Where it bites | Guard |
| --- | --- | --- |
| `DRY_RUN` silently flips (closed in Phase 7, #52: live is now "Apply for real" in Settings, kept in a file, not the plist) | auto-apply defaults it to true; a new plist without `DRY_RUN=false` stops real applying with no error | Settings and Today show the mode, the worker logs it when it starts, and each run's push says "[DRY RUN]" |
| launchd ignores env changes | leads-tracker's and resume-tailor's scripts restart with `kickstart -k` (auto-apply's already does stop then start), which doesn't re-read the plist | Use `stop` then `start` for env changes; fix this once in the merged script |
| Lost logins and keys | `instance/tsenta_oauth.json`, `browser_profiles/`, the VAPID keys and resume-tailor's `.env` are git-ignored and won't move with the repo | Copy them by hand in Phase 1; then run `tools/tsenta_login.py --check` and a test push |
| Double applies at cutover | Old and new services both run the hourly scheduler | Stop and uninstall the old `autoapply` agent before starting the new one |
| Company merge mismatches | auto-apply's free-text company names vs leads-tracker's normalised names | Use leads-tracker's normaliser, and review unmatched names before linking |
| Python version jump | Done in Phase 0: auto-apply already ran on 3.12, and a fresh install of `mcp==2.3.0` and Playwright passes | Phase 0, with the full test suite run before anything else moves |
| Naive UTC datetimes | Every table stores `datetime.utcnow()` without a timezone | Keep naive UTC through Phase 3; convert in a separate migration later |
