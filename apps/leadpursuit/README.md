# LeadPursuit

Part of [Ascend](../../README.md): its pages are under `/leadpursuit`, and setup, `./ascend`, the phone and the one
`.env` are described in the root README. Run tests from the repo root.

It tracks the people in your job search -
recruiters, founders and engineers you reach out to, and the ones who reach
out to you.

Every lead is a person at a company, kept on a kanban **Leads** board by
stage, with how you're in touch (**via** LinkedIn, email, or both), who
started it, a follow-up date, and a dated history of messages and notes.
It doesn't send, read or write messages for you, and there's no AI in it. (**Write reachout** on a lead
opens TailorKit, which drafts one.)

`FOLLOW_UP_AFTER_DAYS` in `.env` (default 7) sets how long until a lead's follow-up date.

## How it works

Its tabs are **Leads · Discover**, at the top on every screen (the phone's bottom bar is the suite's).

### Leads board

Stages are stored on each lead (`routes/leads.py`,
`models.STAGES`): **To reach out → Contacted → Follow up → Replied →
Interviewing → Closed**. Change one by dragging the card by its six-dot handle to another column
(mouse or touch), with the dropdown on the card, or from the lead itself.
Every stage change is logged.

A company with nobody on file yet sits under To reach out as a dashed
company card - *Add a person* (name, email and/or LinkedIn) turns it into a
lead, or *Not interested - remove* drops it.

Tap a name to open the lead in a side drawer:

- **Log it** - "You messaged them", "They messaged you", or a note, with
  where (LinkedIn / email) and the date. Messaging them moves a lead from To
  reach out or Follow up to **Contacted** and sets a follow-up date
  `FOLLOW_UP_AFTER_DAYS` out; their message moves it to **Replied**. A lead
  is never moved backwards (logging an email to someone you're interviewing
  with leaves them in Interviewing).
- **History** - every message, note, and stage change, newest first. Any
  entry's date (and text) can be edited, or the entry removed.
- **Edit details** - name, title, email, LinkedIn, via, who started it,
  follow-up date; or delete the lead.

The follow-up date is always one week (`FOLLOW_UP_AFTER_DAYS`) after your
most recent message to them, recalculated whenever the history changes -
logging, re-dating or removing an entry. If a lead moved to Follow up on its
own and a change makes it not due yet, it goes back to Contacted (one you
moved by hand stays). On that date a lead still under Contacted moves to **Follow
up** on its own, with a line in its history (`services/follow_ups.py`). The
open board checks every 20 seconds (and when you come back to the tab) and
swaps in the changed columns without reloading the page. It waits if you're
mid-drag, typing in a card, or have a lead open. Dragging a card or changing
its stage also updates in place.

*Add a lead* takes a company and optionally a person, via, who started it, a
stage, and a note. "They reached out" logs their first message and starts
the lead under Replied unless you pick another stage.

A card also shows the company's newest opening. **+ DreamList**, there, in a lead and on a company page, puts an
opening in DreamList under To apply, in any stage; it then links to its card there. DreamList keeps its own copy, so
deleting the lead doesn't remove the application.

### Import a list (on Discover)

Every batch of leads lands in **Discover**: the leads inbox brings Duet's
daily file by itself, and **Import a list**, a panel on Discover, takes a
`.xlsx`/`.csv` upload or pasted rows. Columns: **Company** (required),
**Opening title**, **Opening link**, **Recruiter name**, **Recruiter title**,
**Recruiter email**, **Recruiter LinkedIn** (all optional). Headers are matched
loosely. A row with no email is still added (by LinkedIn link or name); a row
with no person at all adds just the company and its opening. An invalid email
or a non-LinkedIn link skips that row, and the skipped lines are listed after
the import. A LinkedIn search link keeps its `?keywords=` part. An older sheet
whose "Posting" column holds role names instead of links still works: they
become the opening title and "Role" is read as the recruiter's title.

The rows go straight into Discover under the day you pick (today by default),
with no preview page: **Keep** puts a lead on the board under To reach out, and
**Dismiss** leaves it off (dismissed rows are deleted at midnight). Kept rows leave the page at midnight too. People already on the board aren't duplicated, and
re-importing the same day's file adds only new rows. The old `/leadpursuit/import` address
opens the panel.

The board's **Add a lead** adds one person by hand, straight to the board.

### LinkedIn connections (the Ascend Chrome extension)

The suite's one Chrome extension, `extensions/ascend/`, has two tabs: **DreamList** saves the posting you're on
(DreamList's side), and **LinkedIn** logs the connection requests you send (#167). The popup opens on the LinkedIn
tab on linkedin.com and on DreamList's elsewhere. To install it: in Chrome open `chrome://extensions`, turn on
Developer mode, **Load unpacked**, and pick that folder (it replaces the DreamList-only one from `extensions/dreamlist`). It talks only to Ascend on this
Mac (`127.0.0.1:8000`), through `/leadpursuit/clip` (`routes/clip.py`, `services/connections.py`), which answers only
an extension.

Its LinkedIn tab has two switches, both off at first:
- **Live tracking:** each request you send (a profile's Connect, or one on a search result or My Network card) puts a
  "LinkedIn connection request sent" line in the lead's history. A lead under To reach out (or Follow up) moves to
  Contacted, with its follow-up date; a lead further along isn't moved back. Off: it does nothing at all.
- **Add new leads** (only with Live tracking on): someone who isn't a lead yet is added under Contacted, with name,
  headline, company (the page's, else the one the headline names) and profile link.

A person is matched by the `/in/<id>` part of their profile link, however it's written. A lead saved with a LinkedIn
people-search link instead (#169) is matched by name: if it's the only one with that name and LinkedIn doesn't show a
different company, the request is logged on it and the search link is replaced by the profile link. Otherwise, and for
a lead with no LinkedIn link and the same name, nothing is guessed: the popup says to check it, and nothing changes or
is added. The same request reported twice in a week is logged once. The note you write with a request is never read.
A request counts when you click Send in LinkedIn's invite dialog (it sits in a shadow root; the script looks there), or
when the Connect button turns to Pending within two minutes. Connect in a profile's More menu (creator profiles)
counts too, and on a profile page the profile's own button turning to Pending is reported even when the click wasn't
seen (#172); a Pending already there when the page opened isn't. While Ascend isn't running, requests wait in the extension
(its icon shows how many) and go once it answers. It only watches your own clicks: it clicks nothing and sends nothing
to LinkedIn. LinkedIn's page details it relies on are in one place (`LI` in `content.js`).

### Company page

Reached from any company name. The people there by stage (live, like the
board; names open the same drawer), recent activity across them, the applications
sent from either lane and the resumes tailored for it, and a sidebar with About
(editable), Roles (add one by hand), and History (imports, merging two records
that turned out to be the same company).

## Data

Everything is in the suite's database, managed by the root `migrations/`: `contacts` (the leads),
`lead_activities` (each lead's history), `search_runs` (how a set of people arrived - an import or "added
by hand"; the name is historical), `discovery_runs` and `candidates` (Discover) and `inbox_files` (Duet's files).
Companies and roles are the suite's shared `companies` and `job_postings`. `instance/` (gitignored) holds only
when the daily jobs last ran and the inbox's last check.

## Tests

From the repo root: `.venv/bin/python -m pytest -q apps/leadpursuit/tests`

No network and an isolated temporary database: the board, stages, logging,
history editing and follow-ups, Discover, Duet's inbox, spreadsheet
parsing and import, and every page rendering.
