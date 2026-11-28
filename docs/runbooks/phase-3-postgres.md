# Phase 3: move the live data to Postgres

**Done Nov 27, 2026; kept as a record and for the rollback.** What has changed since: `DRY_RUN` is gone (live or dry run is "Apply for real" in Settings, #52), so the `DRY_RUN` lines below no longer apply.

After the `phase-3-core` PR is merged. From Phase 3 on, the code needs one database named by `DATABASE_URL`; it won't start without it. So Postgres and the copy come **before** the service restarts on the new code. The two SQLite files are only read, never changed: they stay the rollback.

Run outside 6 AM to 11 PM, after that hour's pass has finished (check `./ascend logs`). It takes about 10 minutes, most of it the Postgres install.

## 1. Install Postgres (once)

Homebrew's install also upgrades a few shared libraries (ca-certificates, lz4, readline, xz, zstd, libunistring), patch versions only. `brew services` adds a launchd agent for Postgres in `~/Library/LaunchAgents`.

```bash
brew install postgresql@17
brew services start postgresql@17
/opt/homebrew/opt/postgresql@17/bin/createdb ascend
/opt/homebrew/opt/postgresql@17/bin/psql ascend -c "select version();"   # PostgreSQL 17.x
```

## 2. Stop the service and take the code

```bash
cd /Volumes/Personal/Projects/_NEW_August_2026/ascend
./ascend stop
git checkout master && git pull
.venv/bin/pip install -r requirements.txt          # adds psycopg, the Postgres driver
```

Add this line to `.env` (by hand; it holds no password, the local Postgres trusts your Mac user):

```
DATABASE_URL=postgresql+psycopg://localhost/ascend
```

## 3. Build the schema and copy the data

```bash
.venv/bin/flask --app app db upgrade                                         # empty schema, revision 0003_one_database
.venv/bin/python tools/copy_to_one_database.py --dry-run                     # copies, checks every count, rolls back
.venv/bin/python tools/copy_to_one_database.py                               # the real copy, same output
```

Each run prints a table of rows in each SQLite file next to rows copied; they must match (on copies of the live files on Nov 26: 4,633 jobs, 18,287 decisions, 35 runs, 24 companies and contacts, 16 roles, 19 TailorKit runs). Any mismatch or error rolls everything back and prints `copy failed, nothing was kept`. The copy runs once: a second run says the database already has rows.

The end of the report lists companies worth a look, such as `Amazon <-> Amazon.com Services LLC`. If two are the same company, merge them later from the company page (History, then Merge into another company).

## 4. Start it again

```bash
./ascend start                     # keeps AutoApply's live mode; add DRY_RUN=false if it was live and you want to be sure
./ascend status
grep "\[migrations\]\|DATABASE_URL" /tmp/ascend.err.log | tail -3   # should print nothing after this start
grep "DRY_RUN=" /tmp/ascend.err.log | tail -1                        # the mode you expect
.venv/bin/python -m core.backup                                       # first Postgres backup, into instance/backups/
```

Then on the phone: Today, AutoApply's history, the leads board (only your companies, as before), and a company page, for example Amazon from the board, which now also lists AutoApply's applications and roles. The next hourly pass's push should arrive as usual.

## Rollback

Nothing in the SQLite files changed, so going back is only code and one `.env` line:

```bash
./ascend stop
git checkout <the master commit before phase-3-core>                 # git log --oneline; the commit before the merge
# remove the DATABASE_URL line from .env
./ascend start
```

The old code reads `jobs.db` and `emailsender.db` exactly as it left them. Anything done between the switch and the rollback (an application, a new lead) exists only in Postgres; note it before rolling back. Postgres can stay installed; `brew services stop postgresql@17` stops it.

From then on, `./ascend migrate` backs up Postgres with `pg_dump` into `instance/backups/` before every migration.
