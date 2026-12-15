# Ascend

Ascend is Omkar's job-search suite: four Flask apps merged into one modular monolith.

| App | Comes from | Path | Does |
|---|---|---|---|
| AutoApply | auto-apply (port 8000, `./autoapply`) | `/autoapply` | Hourly auto-apply through Tsenta, weekdays 6 AM to 9 PM |
| LeadPursuit | leads-tracker (port 8001, `./emailsender`) | `/leadpursuit` | Lead CRM, with a Discover tab (yellow 1) |
| DreamList | new | `/dreamlist` | Manual applications to target companies (red 1, red 2) |
| TailorKit | resume-tailor (port 8002, `./resumetailor`) | `/tailorkit` | Resume and Reachout tabs (red 3) |

## The plan is in docs/plan/

Read these before doing anything, and follow them phase by phase:
- `docs/plan/migration-plan.md`: Phases 0 to 6, risks. **Start here.**
- `docs/plan/build-plan.md`: yellow 1, red 1, red 2, red 3, item 4 (Phase 5).
- `docs/plan/workflow.md`, `docs/plan/suite-decision.md`: background, names, repo layout.
- `docs/design/`: colors, fonts, logo for any UI work. `docs/design/mockups/` has the screen mockups (read its README); use them from Phase 1b on, not before.

Order: Phase 0 (in each old repo) → Phase 1 (merge into this repo) → Phase 5 features, alongside 1b to 4 → Phase 6 last. Phase 7 (fixes from daily use) runs alongside, one GitHub issue each, labelled `phase-7`. Agreed Nov 26: after yellow 1, Phase 1c (one look, done) and Phase 1d (names in the URLs, small fixes) come before red 2, then red 1 and red 3.
Inputs only Omkar has go in `docs/inputs/` (daily leads .xlsx, target companies). Ask for them; never invent them.

If the plan and the code disagree, stop and say so. Don't guess.

## Where the old repos are

Since the Phase 1 cutover (Nov 26) the suite runs from this folder, started by `./ascend` on port 8000: since Phase 4 as two launchd agents, `com.ascend.server` (the website) and `com.ascend.worker` (the background work); the three old agents are uninstalled. The old repos are kept, untouched, as the rollback (`docs/runbooks/phase-1-cutover.md`).

- auto-apply: `/Volumes/Personal/Projects/_NEW_August_2026/job-automation/auto-apply`
- leads-tracker: `/Volumes/Personal/Projects/_NEW_August_2026/job-automation/leads-tracker`
- resume-tailor: `/Volumes/Personal/Projects/_NEW_August_2026/job-automation/resume-tailor`

They were the live apps until the cutover. Read them freely; don't change them.

## Hard rules

1. **Never submit a real application.** Never turn on "Apply for real" (Settings, `instance/settings.json`; it replaced `DRY_RUN` in #52), and keep it off in any process you start. Never run an apply pass, `send-ready-applications`, or the hourly scheduler against the live Tsenta account unless Omkar says so in this session.
2. **Live-app window.** auto-apply runs hourly 6 AM to 9 PM, Monday to Friday (#109; until 11 PM before #165). Do schema changes, service restarts and cutover steps only outside that window, or while "Apply for real" is off.
3. **Secrets stay put.** Never print, copy into chat, commit or edit `.env`, `instance/tsenta_oauth.json`, VAPID keys or `browser_profiles/`. To move them in Phase 1, tell Omkar the exact `cp` commands and let him run them.
4. **Live databases.** Never write directly to the live Postgres database (`DATABASE_URL`, since Phase 3), or to the old `jobs.db` and `emailsender.db` (kept as the rollback). Work on copies. Migrations on the live files run only after a backup and Omkar's go-ahead.
5. **launchd.** Use `launchctl bootout`/`bootstrap` (stop, then start) for env changes. Never `kickstart -k` after editing a plist; it does not reload the env.
6. **Cutover.** Stop and uninstall the old `autoapply` agent before the new one starts, so the hourly scheduler never runs twice.
7. **Ask first** before any `launchctl`, `tailscale serve`, `rm`, `git push --force`, or anything touching `~/Library/LaunchAgents`.

## How to deliver

- One branch and one PR per phase or feature (`phase-0-ci`, `phase-1-merge`, `yellow-1-discover`, …). Never push to `master`/`main`.
- A step is done only when its "Done when" line in the plan is met and the full test suite passes (669 tests at the start: auto-apply 569, leads-tracker 62, resume-tailor 38; 706 on Nov 26; the count only goes up).
- Python 3.12 (Homebrew). Each app keeps its own tests; run them all before every PR.
- Schema changes ship as Flask-Migrate migrations in `migrations/` (`flask --app app db migrate -m "..."`, then review the revision). The app never creates or changes tables at startup. On the live files they run only through `./ascend migrate` (it backs up the database first), after Omkar's go-ahead.
- Rule from the plan: an app may import from `core`, never from another app.
- After each PR, update the matching checkbox in `docs/plan/migration-plan.md` or `build-plan.md`, and add a line to `docs/PROGRESS.md` (date, what merged, what's next, anything Omkar must do on the Mac).

## Known traps (from the plan's Risks table)

- AutoApply applies for real only with "Apply for real" on in Settings (`instance/settings.json`, #52); it's off by default and turning it on asks first. `DRY_RUN` is gone: `./ascend` no longer reads it or writes it into the plists, and its output says nothing about it (Settings and Today show the mode; the worker logs it when it starts). Before #52 a restart without `DRY_RUN=false` once silently stopped real applying (Nov 26); that's why it moved to a setting that survives restarts.
- `mcp==2.3.0` is pinned; it and Playwright install cleanly on 3.12 (checked in Phase 0).
- Company names: AutoApply's are free text; match them with the suite's normaliser (`core/companies.py`) and review unmatched names.
- All datetimes are naive UTC. Keep them that way until a later, separate migration.
- The live service runs from this folder's working tree. Switching branches here changes the code launchd is running, and live data sits in `apps/*/instance/`. Keep this checkout on `master` and do feature work in a git worktree (for example `.worktrees/<branch>`, which is git-ignored); `./ascend restart` after pulling.
- Ascend reads only the `.env` beside its own `app.py` (#104). Flask's loader would also search the folders above, so `flask db upgrade` in a worktree used to reach the live database; now it stops unless `DATABASE_URL` is set. In a branch from before #104, set `DATABASE_URL` first.
- `prompts/resume_tailor.md` limits skills to ones the base resume shows (fixed in red 3; it used to add others). Since #130 it adds no projects or summary, and lists every added bullet and metric in `changes` as "Added, not in your base". Reachout quotes only the base resume. Keep both that way.
