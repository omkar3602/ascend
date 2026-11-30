# Phase 4b: the leads inbox

**Set up Nov 27, 2026; steps 1, 2 and 5 are kept as a record** (the repo and folder were renamed on Nov 28, see the end). Claude Duet saves each day's leads to a private GitHub repo, and the worker imports them into LeadPursuit's Discover queue once a day at 9:55 AM New York time, after Duet's 9 AM run and before the 10 AM summary (since Phase 7, #41 and #79; `LEADS_INBOX_AT=HH:MM` in `.env` moves it). You don't download or upload anything. Duet can't reach the Mac, but the Mac can reach GitHub, so nothing on the laptop is exposed. Discover's Import a list stays as the manual fallback.

## 1. The repo (once)

Create a private repo named `ascend-inbox` on your GitHub account, with a `leads/` folder (GitHub needs a file in it to show the folder, for example `leads/.keep`).

## 2. Can Duet push to it? (once)

Done Nov 27: Duet committed `test/2026-11-27.json` (5 leads, 4 with real LinkedIn profile links). Delete that file whenever you like; Ascend reads only `leads/` and `openings/`.

Open the Duet task that builds the daily leads file and check that it can write to GitHub: for example, ask it to save a test file `leads/test.txt` to `ascend-inbox`.

- **It can:** go on to step 3. Delete `leads/test.txt` (Ascend ignores anything that isn't `.json`, `.xlsx` or `.csv`, so it does no harm either way).
- **It can't:** stop here and tell Claude. The plan's fallback is a single `/api/import` endpoint over Tailscale Funnel with a secret token, which makes one endpoint on the Mac public; it isn't built.

## 3. The end of the Duet task (once)

Add this as the task's last step:

> When today's leads are done, save them to the GitHub repo `omkar3602/ascend-inbox` as `leads/YYYY-MM-DD.json`, with today's date in New York time. The file is `{"rows": [...]}` with one object per lead, and every object has exactly these 7 keys: `company`, `opening_title`, `opening_link`, `recruiter_name`, `recruiter_title`, `recruiter_email`, `recruiter_linkedin`. On a day with none, save `{"rows": []}`. Keep the LinkedIn links. Use an empty string for anything you didn't find. Commit it to the default branch. If today's file is already there, replace it with the whole day's list.

An `.xlsx` with the same 7 columns in the same folder works too (first sheet only, as in Discover's Import a list), if that's easier for Duet. The day always comes from the file name.

## 4. A read-only token (once)

On GitHub: Settings → Developer settings → Fine-grained personal access tokens → Generate new token.
- Repository access: **Only select repositories** → `ascend-inbox`.
- Permissions: **Contents: Read-only** (Metadata: Read-only is added by itself). Nothing else.
- An expiry you're happy to renew; when it expires, Discover says GitHub refused the token.

Then add two lines to `.env` yourself (never paste the token into chat):

```bash
LEADS_INBOX_REPO=omkar3602/ascend-inbox
LEADS_INBOX_TOKEN=<the token>
```

## 5. Deploy

Migration `0006_inbox_files` adds one table, `inbox_files`, and changes nothing else. The service is in dry run, so this can run in the day; with live applying, run it outside 6 AM to 11 PM.

```bash
cd /Volumes/Personal/Projects/_NEW_August_2026/ascend
git checkout master && git pull
./ascend migrate                   # backs up the database, then applies 0006
./ascend restart                   # the worker reads .env again on start
grep "leads inbox" /tmp/ascend-worker.err.log | tail -3
```

The worker's log says `[leads inbox] background thread started` (or `off: set LEADS_INBOX_REPO and LEADS_INBOX_TOKEN` if `.env` doesn't have both). It checks once a day at 9:55 AM; if the Mac was asleep then, it checks on waking, and a worker started after 9:55 checks right away unless it already did that day. `LEADS_INBOX_EVERY_MIN` is no longer read.

## The check (Done when)

A day's Duet file appears in the Discover queue at 9:55 AM, with no download or upload by you:

1. Let Duet's task run (or run it by hand). Its file lands in `ascend-inbox/leads/`.
2. At 10 AM the daily summary on your phone counts the new leads waiting in Discover.
3. LeadPursuit → Discover shows that day's tab with the rows, and the line under the title says when the inbox was last checked and what came in. Nothing is on the board until you Keep it.

For a quicker check after 9:55, `./ascend restart worker` checks straight away unless it already did today.

## How it behaves

- Each file is recorded by its path and git sha (`inbox_files`), so a file imports once. If Duet saves the day again, the new version imports and Discover adds only the rows it didn't have.
- A file it can't read (bad JSON, no date in the name, no Company column) gets one push, and Discover keeps saying which file until it's fixed in the repo.
- If GitHub is down or refuses the token, nothing is recorded, Discover says why, and the 10 AM summary, then the next day's check, try again.
- The token is read-only and only for that repo, so the Mac can never change the inbox.

## Turning it off

Remove `LEADS_INBOX_TOKEN` from `.env` and `./ascend restart worker`. Discover's Import a list works either way. (Settings can also switch off just this check.)

## Renamed Nov 28 (#81): `ascend-inbox`, with `leads/` and `openings/`

The repo `leads-inbox` became **`ascend-inbox`** and its `inbox/` folder became **`leads/`**, next to `openings/`. Both files now have one shape: `{"rows": [...]}` with short lowercase keys, and `{"rows": []}` on a day with nothing.

- Leads keys: `company`, `opening_title`, `opening_link`, `recruiter_name`, `recruiter_title`, `recruiter_email`, `recruiter_linkedin`.
- Openings keys: `company`, `role`, `location`, `link`, `date_posted`.
- The readers still take the older shapes (a bare list, the sheet's own headers).
- `.env` needs `LEADS_INBOX_REPO=omkar3602/ascend-inbox`. The token is tied to the repo, not its name, so it keeps working. The variable names stay `LEADS_INBOX_*`.
- A file is known by its name and git sha, so the days already imported from `inbox/` aren't read again from `leads/`.

## DreamList's openings (Red 1b, #40)

The same repo and token also carry Duet's daily openings: `openings/YYYY-MM-DD.json`, saved at 9 AM and read by the worker's 9:55 AM check into DreamList's Discover (#112; under To apply before). Nothing new to set up: `LEADS_INBOX_REPO` and `LEADS_INBOX_TOKEN` already turn it on. The worker log says `[openings inbox] ...` for each file, and DreamList's board shows the last check. The file's format is in `docs/plan/build-plan.md` (Red 1b).
