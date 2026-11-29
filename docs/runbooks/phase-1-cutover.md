# Phase 1 cutover: from three services to one

**Done Nov 26, 2026; kept as a record and for the rollback.** What has changed since: `DRY_RUN` is gone (live or dry run is "Apply for real" in Settings, #52), each app's path is its name (Phase 1d), the data is in Postgres (Phase 3) and `./ascend` runs two agents (Phase 4).

Run this yourself on the Mac **outside 6 AM to 11 PM** (AutoApply's hourly window), after the `phase-1-merge` PR is merged. It takes about 15 minutes. Nothing here deletes the old repos or their data, so rollback stays one step away.

## 0. Note the current mode

```bash
J=/Volumes/Personal/Projects/_NEW_August_2026/job-automation
A=/Volumes/Personal/Projects/_NEW_August_2026/ascend
"$J/auto-apply/autoapply" status      # "applying: LIVE" or "applying: dry run"
```

Remember which one it says: Ascend starts in dry run unless you pass `DRY_RUN=false` (step 5).

## 1. Build the new venv and run the tests (old services still running)

```bash
cd "$A" && git checkout master && git pull
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install chrome
.venv/bin/python -m pytest -q        # expect 671 passed
```

## 2. Stop and uninstall the three old agents (before anything new starts)

```bash
"$J/auto-apply/autoapply" uninstall
"$J/leads-tracker/emailsender" uninstall
"$J/resume-tailor/resumetailor" uninstall
lsof -nP -iTCP:8000-8002 -sTCP:LISTEN   # should print nothing
```

## 3. Copy secrets and data (services stopped, so the SQLite files are consistent)

Copies, not moves: the old folders stay as the rollback.

```bash
rsync -a "$J/auto-apply/instance/"         "$A/apps/autoapply/instance/"
rsync -a "$J/auto-apply/browser_profiles/" "$A/apps/autoapply/browser_profiles/"
rsync -a "$J/leads-tracker/instance/"      "$A/apps/leadpursuit/instance/"
rsync -a "$J/resume-tailor/instance/"      "$A/apps/tailorkit/instance/"
cp -p "$J/resume-tailor/.env" "$A/.env"
chmod 600 "$A/.env" "$A/apps/autoapply/instance/tsenta_oauth.json"
```

Optional: give the suite its own session key. Without it, the dev default is used, as AutoApply and LeadPursuit did before.

```bash
printf '\nSECRET_KEY=%s\n' "$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> "$A/.env"
```

## 4. Check the copied logins

```bash
cd "$A"
sqlite3 apps/autoapply/instance/jobs.db "PRAGMA integrity_check;"
sqlite3 apps/leadpursuit/instance/emailsender.db "PRAGMA integrity_check;"
.venv/bin/python apps/autoapply/tools/tsenta_login.py --check    # read-only
```

## 5. Start Ascend

```bash
./ascend start                    # if step 0 said "dry run"
DRY_RUN=false ./ascend start      # if step 0 said "LIVE"
./ascend status                   # AutoApply, LeadPursuit and TailorKit all "responding"
grep DRY_RUN /tmp/ascend.log      # the startup line states the mode
```

## 6. Tailscale: one path instead of three

`/` already points at port 8000, which is Ascend's port. Remove the two old paths:

```bash
tailscale serve status
tailscale serve --https=443 --set-path=/leads off
tailscale serve --https=443 --set-path=/resume off
tailscale serve status            # / -> http://127.0.0.1:8000 stays; other apps' paths (/ticket, /workouts) are untouched
```

Then on the phone: open `/`, `/leads` and `/resume` from the existing bookmarks. There is no test-push button; every scheduled pass sends an "Auto-apply run" notification, so check that the next one arrives.

## Rollback

```bash
cd "$A" && ./ascend uninstall
"$J/auto-apply/autoapply" start            # add DRY_RUN=false if it was LIVE
"$J/leads-tracker/emailsender" start
"$J/resume-tailor/resumetailor" start
tailscale serve --bg --set-path=/leads 8001
tailscale serve --bg --set-path=/resume 8002
```

Any data written by Ascend in the meantime stays in `apps/*/instance/` and isn't copied back. If Tsenta has rotated its refresh token since the cutover, the old copy of `tsenta_oauth.json` is stale: run the old repo's `tools/tsenta_login.py --check`, and sign in again if it fails.

## Done on 2026-11-26

Run by Claude at 5:05 PM, after the 5 PM pass (run 31) finished and with the daily cap already reached (Omkar's go-ahead). AutoApply was LIVE, so Ascend started with `DRY_RUN=false`. All copies were byte-identical, both integrity checks said ok, and the Tsenta check passed. `/`, `/leads` and `/resume` answer over the Tailscale HTTPS address from the one service on port 8000. Left for Omkar: open the bookmarks on the phone, and check that the 6 PM pass's "Auto-apply run" notification arrives.
