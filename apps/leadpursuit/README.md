# Email Sender

Local Flask app for recruiter outreach - the outbound half of the job search,
next to [auto-apply](../auto-apply)'s inbound half. Bring a spreadsheet of
recruiters (company, email, and optionally an opening link and a name) and
it:

1. groups rows sharing a company and opening link into one batch,
2. reads the actual posting for any opening that's just a link,
3. tailors your resume to that role and renders the PDF once, and
4. writes **one** email about the role and copies it per recruiter with
   their first name in the greeting.

Nothing is sent automatically. Drafts land in an inbox where you read, edit,
and send each one from your own Gmail account. Replies come back into the
same view as threads.

Standalone from auto-apply: own venv, own SQLite database, own port, own
launchd service. Same visual theme, same Flask + Jinja + vanilla-JS stack.

There is no recruiter-lookup service (Apollo/Hunter/etc.) - you supply who
to email. The only recurring cost is whatever model you point at OpenRouter,
used for drafting, tailoring, and reading the postings you link to - pick
anything from openrouter.ai/models, cheap or expensive, and switch anytime
by changing one env var.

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
| `OPENROUTER_API_KEY` | openrouter.ai/keys | drafting, resume tailoring, reading imported postings - via whatever model `OPENROUTER_MODEL` names |
| `SECRET_KEY` | any long random string | signs the session used during the Gmail OAuth handshake |

`OPENROUTER_MODEL` (`.env`, defaults to `anthropic/claude-opus-5`) is any
model slug from [openrouter.ai/models](https://openrouter.ai/models) - swap
it anytime, no code changes. One tradeoff to know: not every model behind
OpenRouter enforces valid JSON as reliably as a frontier model does.
`services/llm.py` asks for JSON mode, parses tolerantly, and gives the model
one chance to fix its own output if it didn't validate the first time - but
a genuinely weak model can still fail a batch outright (visible in that
batch's step log) where a stronger one would have succeeded.

### Gmail (one-time, in the Google Cloud console)

The app sends as you and reads replies, so it needs an OAuth client of your
own. This is the only setup step that can't be done from the terminal.

1. [console.cloud.google.com](https://console.cloud.google.com) → new project → **APIs & Services → Library → Gmail API → Enable**.
2. **OAuth consent screen** → External → fill in the app name → add your own
   Google account under **Test users** (an unverified app can only be used by
   listed testers, which is exactly right for a personal tool).
3. **Credentials → Create credentials → OAuth client ID → Web application.**
   Authorized redirect URIs - add both:
   - `http://localhost:8001/settings/gmail/callback`
   - `https://<your-mac>.<your-tailnet>.ts.net/mail/settings/gmail/callback`
4. Download the JSON and save it as `instance/gmail_client_secret.json`.
5. Start the app, open **Settings → Connect Gmail**, approve. The refresh
   token lands in `instance/gmail_token.json` (gitignored).

Scopes requested: `gmail.send` and `gmail.readonly` - nothing that can
modify or delete mail.

### Your resume

Open **Settings**. Paste the text of your current resume into the import box
(the model turns it into the structured form) or fill the form by hand. This
structured content is what every email and PDF is generated from - tailoring
can reword your summary and bullets for a specific opening, but it has no
way to add a job, a degree, or a skill that isn't already here.

**Outreach notes** is the one field that isn't on the resume: target roles,
timing, location/visa constraints. The drafter reads it; the PDF doesn't
print it.

## Run

```bash
.venv/bin/python app.py      # http://localhost:8001 - redirects to the inbox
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
(`launchctl kickstart -k` reuses the loaded job). Those need
`stop` then `start`. `.env` changes are fine with `restart`.

## Phone access (Tailscale)

auto-apply already owns the root of your tailnet URL (port 8000). This app
mounts under a path on the same hostname:

```bash
./emailsender serve          # = tailscale serve --bg --set-path=/mail 8001
```

Then open `https://<your-mac>.<tailnet>.ts.net/mail` on your phone (same
Tailscale account). The service runs with `URL_PREFIX=/mail` so every link
the app renders carries the prefix; the middleware in `app.py` also accepts
requests whether or not Serve strips `/mail` before proxying, so it works
either way that Tailscale behaves.

To confirm after first setup: open the phone URL, click into History, and
check the address bar still starts with `/mail`. If links drop the prefix,
the service was started without `URL_PREFIX` - `./emailsender stop && ./emailsender start`.

Everything the auto-apply README says about Tailscale still applies: the Mac
must be awake and online (the launchd agent's `caffeinate -s` handles the
plugged-in case; a closed MacBook lid still sleeps it), and nothing is
public - only devices on your tailnet can reach the URL.

## How it works

### 1. Import a spreadsheet

`/import` takes a `.xlsx`/`.csv` upload or pasted rows. Only **Company** and
**Recruiter email** are required; **Opening link**, **Recruiter name**, and
**Role title** are optional (blank link = general outreach with the default
resume; blank name = "Hi there,"). Column headers are matched loosely - see
the Import page for the exact aliases understood (e.g. "E-mail", "Job URL",
"Position" all work).

Rows sharing a company and opening link are grouped into one batch. A
preview screen shows exactly what will be created - new companies vs.
joining an existing one, and any rows that will be skipped with why - before
anything is written. Confirming queues one `DraftBatch` per group
immediately; there's no separate search or selection step, since the
spreadsheet already said who to email and what role to write about.

An imported opening starts as just a link. The first batch that uses it has
the model fetch the actual posting (`services/opening_fetch.py` loads the
page with headless Chrome, the same approach auto-apply uses for job
descriptions, since OpenRouter has no server-side fetch tool of its own)
before tailoring, so the resume and email are written from the real posting
text, not just its title. A posting that can't be loaded or doesn't read as
a real job posting (expired, login wall) degrades to general-interest
drafting rather than failing the batch.

Re-importing the same people later reuses the existing company, contact,
and opening rows instead of duplicating them - only genuinely new rows
create anything.

### 2. Add more recruiters or a second role (optional)

The company page has a form for drafting again against the same company
without a new import: tick recruiters (select all/none) and pick a role -
every opening on file, or "General outreach" - then submit. Only recruiters
with a known email can be ticked; anyone without one is shown greyed out
(bring them in through another import to make them draftable). **Add a
role** lets you paste in a title/URL/description by hand if you want to
target something that didn't come from a spreadsheet row.

### 3. Draft (background)

`automation/draft_worker.py` runs the batch, one daemon thread with a
claim-before-work queue (same pattern as auto-apply's apply queue):

| Step | Failure behaviour |
|---|---|
| Preflight: OpenRouter key set, resume profile filled in | **fails the batch before anything else runs** |
| Partition selected contacts by whether they have an email | anyone without one is listed in the batch's notes, not drafted |
| Fetch the posting if the role is a link with no text yet | degrades to drafting from the title alone |
| Tailor the resume to the chosen role and render the PDF **once** | falls back to the default resume, then to no attachment |
| Write **one** email for the role (never about a recruiter); the body starts with the literal `Hi {first_name},` | fails the batch |
| One `EmailMessage` per recruiter with an email, greeting filled in | - |

Anything that degraded is in the batch's step log on the company page; the
batch ends `completed_with_errors` instead of `completed`. A batch left
`running` by a crash is flagged `failed` at the next start, never silently
re-run.

## Inbox

Folders: Drafts, Sent, Replies, Failed, All - filterable by company. On a
wide screen the reading pane loads in place; on a phone it's list → message
with a real back button.

- **Drafts** are editable per copy - editing one recruiter's email doesn't
  touch the others from the same batch. *Send* saves your edits first, then
  sends through Gmail with the PDF attached. The row moves to Sent.
- **Sent** messages show the thread. `automation/gmail_poller.py` re-reads
  every sent thread every two minutes and stores new messages keyed on
  Gmail's message id, so nothing is double-inserted. *Check for replies*
  runs it on demand. An open message also polls itself every 30s.
- **Failed** keeps the Gmail error on the message; edit and *Send again*.

## Data

`instance/emailsender.db` (SQLite, WAL). Tables: `companies`, `search_runs`
(one row per import batch - the name is historical), `contacts` (unique per
company on imported email), `job_openings` (imported or manually added),
`draft_batches`, `email_messages`, `thread_messages`, `resume_profile` (one
row), `merge_log`. Rendered PDFs go to `instance/resumes/<company>/batch-<id>/`.

Schema changes: the app runs `db.create_all()` at startup (creates missing
tables, never alters existing ones) and Flask-Migrate is wired up for the
rest. First time: `.venv/bin/flask db init && .venv/bin/flask db stamp head`;
after a model change: `flask db migrate -m "..." && flask db upgrade`.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

No network, no keys: dedup/merge logic, schema shape checks, tailoring
guards, greeting substitution, spreadsheet parsing (CSV and .xlsx, header
aliases, row validation, grouping), Gmail message parsing, the draft worker
with every external call stubbed, every page rendering, the import →
preview → confirm → draft flow, the prefix middleware, and a real
headless-Chrome PDF render.

What's only checked by hand, because it needs real credentials or sends
real mail: the Gmail consent flow and a test send, one end-to-end import
with a real posting link, and the phone URL.
