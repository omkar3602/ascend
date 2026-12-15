# Automations that run on a schedule

Reviewed Nov 28, 2026, for issue #72. Everything that runs by itself, how often, and where to turn it off. Times are New York time. The measurements come from the run history and logs of Nov 25 to 28, read only.

## Decisions for Omkar

| # | Question | What the data says | Recommendation | Decision |
|---|---|---|---|---|
| 1 | Push after every hourly run? | 18 a day, each to 2 registered devices, sent even when nothing passed and while "Hourly run applies for real" is off (all 22 scheduled dry runs since Nov 27). | Push only when a run applied to something, needs you or failed. Auto History still lists every run. | Keep as it is |
| 2 | Is hourly too often for the apply run? | It takes jobs up to 3 hours old, so consecutive runs mostly see the same jobs. Since the 3-hour limit started, 62 different jobs passed the rules. A run every 2 hours plus one at 11 PM would have seen all 62; every 2 hours alone, 61; every 3 hours, 48. | Keep hourly while applying for real: early applications are the point. If it stays in dry run, every 2 hours loses almost nothing. While applying for real, every 2 hours would also need a higher 10-per-run cap (10 and 11 AM on Nov 27 passed 14 between them). Not every 3 hours. | Keep as it is |
| 3 | Run it 6 AM to 11 PM? | In live runs, 6 AM to 11 AM brought 118 of the 180 applications, 9 PM to 11 PM one. The Nov 25 and 26 evenings had hit the cap, so this says little about evening postings: 7 of the 62 jobs above first appeared at 10 or 11 PM. | Keep the hours. |  keep the hours, the 6 am run should only look for the past 3 hours.  |
| 4 | Run it at all while in dry run? | In dry run it still scrapes JobRight and Simplify, opens a browser for JobRight, reads Tsenta's feed and takes about 1.5 minutes. Twelve dry runs on Nov 28 found 12 different jobs. | If you don't plan to apply for real soon, turn off "Hourly apply run" in Settings: no code needed. |  when in dry run, it should automatically stop scraping jobs. |
| 5 | Two inbox checks at 9:55, then again inside the 10 AM summary? | The second check repeats the first 5 minutes later. It costs a few GitHub requests and is the only retry if GitHub can't be reached at 9:55. | Keep. | Keep it as it is |
| 6 | Full tests on every PR and again on every merge? | 1,044 billed minutes in 3 days (GitHub's free plan for private repos allows 2,000 a month; your plan wasn't readable from here). About 363 of them were one master run on Nov 28 that hung until GitHub's 6-hour limit. | Give both jobs a 15-minute limit, so a hang can't cost 6 hours. Drop the run after a merge if minutes run short: a PR's run already tests it merged into master. |  keep only the PR merge and drop the run after the merge. For the PR merge, give it a 15-minute limit. |
| 7 | Anything else to remove? | Everything else below is quick, used, or only runs while a page is open. | Keep. | Keep |

Done in the same PR (Omkar's decisions, Nov 28):

- **3:** the 6 AM run already looked only at the past 3 hours, like every run (`filters.MAX_AGE`); a test now holds it to that. Jobs posted between about 11 PM and 3 AM are never picked up.
- **4:** in dry run the hourly run no longer scrapes Simplify and JobRight. It still reads Tsenta's feed and reports, with its push. Swipe mode gets new Simplify and JobRight jobs only from the Sync Jobs buttons until "Hourly run applies for real" is on.
- **6:** tests run on pull requests only, with a 15-minute limit on each job.

## On a clock

All of these run in the worker (`com.ascend.worker`). Each clock checks every minute instead of sleeping until its time, so one missed while the Mac slept runs late instead of not at all. Daily jobs never run twice in a day.

| Automation | When | What it does | Notifies you | Off switch | Verdict |
|---|---|---|---|---|---|
| **AutoApply: hourly apply run** | Monday to Friday, every hour, 6 AM to 9 PM (16 a day; until 11 PM before #165) | Scrapes Simplify and JobRight (only when applying for real), reads Tsenta's feed, updates earlier applications from Tsenta, runs the rules, applies (or only reports, in dry run), deletes decisions older than 14 days. Up to 10 applications a run, 60 a day, one per company a day | After every run, and once when the daily cap is reached | Settings: Hourly apply run; Hourly run applies for real | Keep; no scraping in dry run |
| **AutoApply: answers given in Tsenta** (added Nov 30, #129) | Every 5 minutes, any day, only while an application needs you or is still being sent | Re-reads those applications from Tsenta, so one you answer there leaves Needs you. Reads only; no call when nothing is waiting | No | None | Keep |
| **LeadPursuit: Duet's leads** | Monday to Friday, 9:55 AM | Imports new files from the inbox repo's `leads/` into Discover | Only for a file it can't read | Settings: Duet's leads at 9:55 AM | Keep |
| **DreamList: Duet's openings** | Monday to Friday, 9:55 AM | Imports new files from `openings/` into Discover | Only for a file it can't read | Settings: Duet's openings at 9:55 AM | Keep |
| **Today: daily summary** | Monday to Friday, 10 AM | Checks both inboxes again, then sends one push of what's waiting in the apps; nothing if nothing is waiting | Once a day at most | Settings: 10 AM daily summary | Keep |
| **LeadPursuit: dismissed cleanup** | Every day, midnight | Deletes leads dismissed the day before, for good | No | None | Keep |

`LEADS_INBOX_AT` in `.env` moves the 9:55 checks. The other times are in the code.

## Waiting for work, every few seconds

Also in the worker. These look for a queued row in the database, so they cost almost nothing while idle, and they do no work until you queue something.

| Automation | How often | What it does | Off switch | Verdict |
|---|---|---|---|---|
| **AutoApply: apply queue** | Every 3 seconds | Sends the jobs you swiped right on, one at a time. Always real applications | Settings: Send the jobs you pick | Keep |
| **TailorKit: tailoring queue** | Every 2 seconds, in each of its 2 threads | Runs the tailorings you started | None | Keep |

The worker's main thread also wakes every 5 seconds to see whether it was told to stop.

## Only while a page is open

| Automation | How often | What it does | Off switch | Verdict |
|---|---|---|---|---|
| **LeadPursuit: board refresh** | Every 20 seconds, and on coming back to the tab; paused while the tab is hidden | Refreshes the board if something changed | Close the page | Keep |
| **LeadPursuit: move due leads to Follow up** | With that refresh, and when the board or a company page loads | Moves Contacted leads whose follow-up date has come. No page open: it catches up the next time one is | Settings: Move due leads to Follow up | Keep |
| **DreamList: nudge** | When DreamList or Today loads, and in the 10 AM summary | Tags Applied cards with no change in 14 days. Saves nothing | Settings: Nudge on Applied cards | Keep |
| **AutoApply: sync and apply status** | Every 2 or 3 seconds, until the sync or application finishes | Updates the button or card you clicked | Stops by itself | Keep |
| **TailorKit: tailoring progress** | Every 2 seconds (4 after an error), until the run finishes | Updates the progress page | Stops by itself | Keep |

## Outside the apps

| Automation | When | What it does | Where to change it | Verdict |
|---|---|---|---|---|
| **Duet: daily leads** | 9 AM (Nov 28's file arrived at 9:04) | Saves `leads/YYYY-MM-DD.json` to `ascend-inbox` | Duet | Keep |
| **Duet: daily openings** | 9 AM; first scheduled run Nov 29 (the only file so far was the Nov 28 test) | Saves `openings/YYYY-MM-DD.json` to `ascend-inbox` | Duet | Keep |
| **launchd: website and worker** | At login, and within about 30 seconds if one stops | Keeps `com.ascend.server` and `com.ascend.worker` running. Both hold the Mac awake while it's on power (`caffeinate -s`) | `./ascend stop` / `uninstall` | Keep |
| **Homebrew: PostgreSQL 17** | At login | The database | `brew services` | Keep |
| **GitHub Actions: tests** | Every push to a PR (not on a schedule); 15 minutes at most | All tests twice: SQLite and Postgres | `.github/workflows/tests.yml` | Keep, PRs only |

There is no cron job, no timed launchd agent and no scheduled GitHub workflow for Ascend. The old agents (`com.autoapply.server`, `com.emailsender.server`, `com.resumetailor.server`) are gone, so nothing runs twice. Duet's times are from its commits and the plan; its own schedule can't be read from the Mac.

## Already cut in Phase 7

- Leads inbox: every hour to once a day (#41).
- AutoApply's 11 AM and LeadPursuit's 9 AM reminders: one 10 AM summary (#79).
- "New items" pushes from both inboxes: counted in that summary instead (#79).
- AutoApply's hourly run and both inbox checks: every day to Monday to Friday (#109).
