# Phase 2: stamp the live databases

**Done Nov 26, 2026; kept as a record.** What has changed since: one Postgres database replaced the two SQLite files (Phase 3, backups in `instance/backups/`), and `DRY_RUN` is gone (#52).

After the `phase-2-migrations` PR is merged. The live `jobs.db` and `emailsender.db` already have every table, so they're **stamped** at `0001_baseline` (an `alembic_version` table is added to each, nothing else changes) rather than upgraded. A stamped copy of each was checked against the models on Nov 26: 0 differences.

Run outside 6 AM to 11 PM. It takes about a minute.

```bash
cd /Volumes/Personal/Projects/_NEW_August_2026/ascend
git checkout master && git pull
./ascend migrate stamp 0001_baseline       # backs up both databases into apps/*/instance/backups/, then stamps
DRY_RUN=false ./ascend restart             # keep DRY_RUN=false if AutoApply is live
grep "\[migrations\]" /tmp/ascend.err.log | tail -2   # should print nothing after this restart
./ascend status
```

If the restart logs `[migrations] the ... database is at no revision`, the stamp didn't land: run the `./ascend migrate stamp 0001_baseline` line again.

**Rollback:** nothing to undo for the data. Older code ignores the `alembic_version` table. To go back to the old code, check out the previous commit and restart; the backups in `apps/*/instance/backups/` are there if anything else went wrong.

From then on every schema change is a revision in `migrations/versions/`, applied with `./ascend migrate`.
