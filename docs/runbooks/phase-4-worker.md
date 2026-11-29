# Phase 4: start the worker

**Done Nov 27, 2026.** "From now on" below still holds; the deploy steps are kept as a record. What has changed since: `DRY_RUN` is gone (#52; the worker's log says "Apply for real is off (report only…)" instead), and the two morning reminders became the 10 AM summary (#79).

After the `phase-4-worker` PR is merged, and after Phase 3 is live (`docs/runbooks/phase-3-postgres.md`): the worker's queues are database rows.

From Phase 4 on, Ascend is two launchd agents. `./ascend` installs and runs both:

| Agent | Runs | Logs |
| --- | --- | --- |
| `com.ascend.server` | the website, `app.py` | `/tmp/ascend.log`, `/tmp/ascend.err.log` |
| `com.ascend.worker` | `worker.py`: AutoApply's apply worker and hourly scheduler, Duet's two inboxes, the nightly clean-up of dismissed leads, the 10 AM summary, TailorKit's tailoring runs | `/tmp/ascend-worker.log`, `/tmp/ascend-worker.err.log` |

Run outside 6 AM to 11 PM, after that hour's pass has finished. It takes a minute. The restart writes a second plist to `~/Library/LaunchAgents/com.ascend.worker.plist`.

```bash
cd /Volumes/Personal/Projects/_NEW_August_2026/ascend
git checkout master && git pull
./ascend restart                   # both agents; keeps AutoApply's live mode for both
./ascend status                    # web: running, worker: running, the apps responding
grep "\[worker\] started\|DRY_RUN=" /tmp/ascend-worker.err.log | tail -2   # the worker's mode is the one you expect
```

Only the worker starts the hourly scheduler: the website's log no longer says `[auto-apply schedule] background thread started`; the worker's does.

**The check (Done when):** start a resume in TailorKit, then while it says "Tailoring to the job description", run `./ascend restart web`. The page comes back and the run finishes. In the same way an hourly pass carries on through `./ascend restart web` (its push still arrives).

**From now on:**
- `./ascend restart web` after a change that's only pages or templates: nothing in flight is touched.
- `./ascend restart` (both) after pulling code. Restarting the worker puts a half-done tailoring run back in the queue to start over, and flags an apply caught mid-submission as Apply failed for you to check in Tsenta, as before. So restart the worker between passes.

**Rollback:** remove the worker agent first, so the hourly scheduler never runs twice, then go back to the old code; its website agent runs the background work itself again:

```bash
launchctl bootout gui/$(id -u)/com.ascend.worker
rm ~/Library/LaunchAgents/com.ascend.worker.plist
git checkout <the master commit before the merge>
./ascend restart                   # the old script knows only the website agent
```
