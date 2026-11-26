# Progress

One line per merged PR: date · what merged · what's next · anything Omkar must do on the Mac.

- 2026-11-26 · Plan final (doc "Ascend: Daily Workflow & Build Plan"), `ascend` repo created · Next: Phase 0 · Mac: back up `instance/` folders, both `.env` files, `browser_profiles/`
- 2026-11-26 · Phase 0: CI on Python 3.12 in all three repos, green (auto-apply PR #1, leads-tracker PR #1, resume-tailor PR #1, all on `phase-0-ci`); plan corrected to 669 tests, one `.env`, auto-apply already on 3.12 · Next: Phase 1 (merge into `ascend/`) · Mac: merge the three PRs; backups done
- 2026-11-26 · Phase 1 (PR `phase-1-merge`): the three repos in `apps/` with full history, one app factory (`app.py`) at `/`, `/leads`, `/resume`, both SQLite files as binds, one `.env`, one `./ascend` launcher on port 8000, empty `apps/dreamlist`; 671 tests (669 + 2 import-boundary tests) · Next: cutover, then Phase 1b and yellow 1 · Mac: after merging, run `docs/runbooks/phase-1-cutover.md` outside 6 AM to 11 PM (copies `instance/`, `browser_profiles/`, `.env`; uninstalls the old agents; removes the `/leads` and `/resume` Tailscale paths)
