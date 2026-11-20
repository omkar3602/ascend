# Email Sender

Local Flask app for startup outreach - the outbound half of the job search,
next to [auto-apply](../auto-apply)'s inbound half. It finds startups that are
hiring, keeps every recruiter you want to reach on a kanban-style **Leads**
board, drafts a short email (with your resume attached, tailored to the role
when there's a posting link), and tracks replies and follow-ups.

Nothing is sent automatically. Drafts land in an inbox where you read, edit,
and send each one from your own Gmail account. Replies come back into the
same view as threads.

Standalone from auto-apply: own venv, own SQLite database, own port, own
launchd service. Flask + Jinja + vanilla JS, dark Linear-style theme, built to
work on a phone.

There is no paid recruiter-lookup service - startups come from Y Combinator's
public directory and you supply the recruiter emails. The only recurring cost
is whatever model you point at OpenRouter, used for drafting, tailoring, and
reading the postings you link to.

## Setup

**Python 3.12 from Homebrew** - the `openrouter` and `playwright` packages
need >= 3.10, which rules out the Xcode system Python that auto-apply uses.

```bash
brew install python@3.12          # once
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chrome   # no-op if Chrome is already installed
cp .env.example .env               # then fill in the keys below
```

### Keys (`.env`)

| Key | Where to get it | Used for |
|---|---|---|
| `OPENROUTER_API_KEY` | openrouter.ai/keys | drafting, resume tailoring, reading posting links - via whatever model `OPENROUTER_MODEL` names |
| `SECRET_KEY` | any long random string | signs the session used during the Gmail OAuth handshake |

Optional: `OPENROUTER_MODEL` (any slug from
[openrouter.ai/models](https://openrouter.ai/models), defaults to
`anthropic/claude-opus-5`), `FOLLOW_UP_AFTER_DAYS` (default 6),
`BATCH_WARN_ABOVE` (default 10). Weaker models are less reliable at returning
valid JSON; `services/llm.py` parses tolerantly and retries once, but a batch
can still fail where a stronger model would succeed.

### Gmail (one-time, in the Google Cloud console)

The app sends as you and reads replies, so it needs an OAuth client of your
own. This is the only setup step that can't be done from the terminal.

1. [console.cloud.google.com](https://console.cloud.google.com) → new project → **APIs & Services → Library → Gmail API → Enable**.
2. **OAuth consent screen** → External → fill in the app name → add your own
   Google account under **Test users**.
3. **Credentials → Create credentials → OAuth client ID → Web application.**
   Authorized redirect URIs - add both:
   - `http://localhost:8001/settings/gmail/callback`
   - `https://<your-mac>.<your-tailnet>.ts.net/mail/settings/gmail/callback`
4. Download the JSON and save it as `instance/gmail_client_secret.json`.
5. Start the app, open **Settings → Connect Gmail**, approve. The refresh
   token lands in `instance/gmail_token.json` (gitignored).

Scopes requested: `gmail.compose` (create, update and send drafts) and
`gmail.readonly` (read reply threads).

### Your resume

Open **Settings**:

- **Resume library** - your finished resumes, one per kind of role, stored as
  `instance/resume_library/<Role_Name>/<file>.pdf` (add or replace them from
  Settings, or drop folders in by hand). Whichever you pick is attached
  byte-for-byte. One is marked default.
- **Resume profile** - paste your resume text into the import box (the model
  structures it) or fill the form. It feeds the email's background line and
  the "Tailor to the posting" option, which renders a one-page PDF from it;
  tailoring can reword bullets for a posting but can't invent a job, degree
  or skill that isn't here.

Every place you draft (a lead card, *Draft all*, the company page, the import
preview) has a **Resume** dropdown: a specific library resume, *Auto-match*
(the library resume whose name matches the job title, else your default), or
*Tailor to the posting (AI)*, or *No resume (email only)*, which attaches
nothing and swaps the closing line for one that doesn't mention an
attachment. Cards and the company page pre-select the match for the role.

## Run

```bash
.venv/bin/python app.py      # http://localhost:8001 - opens on the Leads board
```

Or as a background service that survives screen lock and logout:

```bash
./emailsender start          # installs a launchd agent, wraps the app in caffeinate -s
./emailsender status         # pid, HTTP health, phone URL
./emailsender logs
./emailsender restart        # picks up code and .env changes
./emailsender stop
```

`restart` does **not** re-read `PORT`/`TZ`/`URL_PREFIX` from the plist
(`launchctl kickstart -k` reuses the loaded job). Those need `stop` then
`start`.

## Phone access (Tailscale)

auto-apply already owns the root of your tailnet URL (port 8000). This app
mounts under a path on the same hostname:

```bash
./emailsender serve          # = tailscale serve --bg --set-path=/mail 8001
```

Then open `https://<your-mac>.<tailnet>.ts.net/mail` on your phone. The
service runs with `URL_PREFIX=/mail` so every link carries the prefix; the
middleware in `app.py` accepts requests whether or not Serve strips `/mail`.
If links on the phone drop the prefix, the service was started without
`URL_PREFIX` - `./emailsender stop && ./emailsender start`.

The Mac must be awake and online (the launchd agent's `caffeinate -s` covers
the plugged-in case; a closed lid still sleeps it). Nothing is public - only
devices on your tailnet can reach the URL.

## How it works

The navbar is **Leads · Inbox · Find · Import · Settings**. On a phone it
becomes a bottom tab bar.

### Leads board

Every company and recruiter sits in exactly one column. Nothing about the
stage is stored - it's worked out from the messages each time, so the board
can't disagree with the inbox (`routes/leads.py`).

| Column | Who's in it | Action on the card |
|---|---|---|
| **Need email** | a company with no recruiter email yet (e.g. just added from Find), or a recruiter whose last email bounced | *Add recruiter email* / *Add a different email* - moves it to To reach out; a bounced lead can also be dismissed |
| **To reach out** | a recruiter with an email and nothing drafted | *Draft email* - one tap, default options |
| **Draft ready** | a draft waiting for review | *Review & send* (opens it in the inbox) |
| **Emailed** | sent, no reply yet, inside the follow-up window | *View thread* |
| **Follow up** | sent `FOLLOW_UP_AFTER_DAYS`+ days ago, no reply | *View thread* |
| **Replied** | they wrote back | *Read reply* |

*Draft email* tailors to the company's newest posting link if it has one;
otherwise it writes the general-interest email with your default resume.

Automatic delivery notices are told apart from real replies when the poller
stores them (`services/bounce.py`). A bounce never counts as a reply, and a
delay notice ("still trying") only adds a tag in the inbox - the lead stays
under Emailed.

### Find startups

`/startups` lists Y Combinator companies currently marked as hiring, from the
community mirror of YC's directory (`yc-oss.github.io`, no key; cached for 12
hours in `instance/yc_hiring.json`). Filter by US / remote / anywhere, team
size, batch year, and keywords. *Add to leads* creates the company (website
and YC jobs page attached) in **Need email**.

### Import

`/import` takes a `.xlsx`/`.csv` upload or pasted rows. Only **Company** and
**Recruiter email** are required; **Opening link**, **Recruiter name**, and
**Role title** are optional. Headers are matched loosely. A preview shows what
will be created before anything is written; confirming queues one draft batch
per (company, opening link) group. Re-importing the same people reuses the
existing rows. Batch options (skip tailoring, resume only, generic line, tone,
an editable email body) are under a collapsed section on the preview.

### Company page

Reached from any card. Pick recruiters and a role (or general outreach), set
batch options, add a role by hand, see each batch's step log, or merge two
records that turned out to be the same company.

### Drafting (background)

`automation/draft_worker.py` runs one batch at a time from a claim-before-work
queue:

| Step | Failure behaviour |
|---|---|
| Preflight: OpenRouter key set, resume profile filled in | **fails the batch** |
| Keep only selected recruiters who have an email | the rest are listed in the step log |
| Read the posting if the role is a link with no text yet (headless Chrome; Workday via its JSON API) | degrades to drafting from the title alone |
| Tailor the resume and render a one-page PDF **once** | falls back to the default resume PDF |
| Write **one** email from the hard template (only the persuasion sentence is model-written) | fails the batch |
| One draft per recruiter, greeting filled in, mirrored into Gmail Drafts | a Gmail failure is noted; the in-app draft still works |

Degraded steps end the batch `completed_with_errors`. A batch left `running`
by a crash is flagged `failed` at the next start, never silently re-run.

### Inbox

Folders: Drafts, Sent, Replies, Failed, All - filterable by company, and
refreshed live. Drafts are editable per copy and stay in sync with Gmail
Drafts; *Send* pushes your edits first and sends with the PDF attached.
`automation/gmail_poller.py` re-reads every sent thread every two minutes;
*Check for replies* runs it on demand. Once someone replies, a reply box
under the thread answers them from your Gmail in the same thread (to
whoever wrote last, no attachment).

## Data

`instance/` holds everything local (gitignored): `emailsender.db` (SQLite,
WAL), `default_resume.pdf`, rendered PDFs under `resumes/`, the Gmail client
secret and token, and the YC cache.

Tables: `companies`, `search_runs` (how a set of contacts arrived - an import
or "added by hand"; the name is historical), `contacts`, `job_openings`,
`draft_batches`, `email_messages`, `thread_messages`, `resume_profile` (one
row).

`db.create_all()` runs at startup and creates missing tables but never alters
existing ones - a new column on an existing database needs a manual
`ALTER TABLE` (or Flask-Migrate, which is wired up).

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

No network, no keys, and an isolated temporary database: the leads-board
stage logic, Find startups filtering, spreadsheet parsing and the import
flow, the draft worker with every external call stubbed, Gmail message
parsing, every page rendering, and a real headless-Chrome PDF render.

Checked by hand only (needs real credentials or sends real mail): the Gmail
consent flow and a test send, an end-to-end draft from a real posting link,
and the phone URL.
