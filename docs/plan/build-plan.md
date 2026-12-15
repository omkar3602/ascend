# Build plan

Only red 2 needs a new app. The suite becomes four apps: AutoApply (auto-apply; automated applying, unchanged apart from one guard), LeadPursuit (leads-tracker renamed; yellow 1), DreamList (new; red 1 and red 2) and TailorKit (resume-tailor renamed; red 3). After Phase 1 merges the repos into ascend/, the build order is: yellow 1, red 2 (it creates DreamList), red 1 (its Excel import feeds DreamList), red 3, then item 4. Since Nov 26, Phase 1c (one look: every page on the design tokens, migration plan) and then Phase 1d (each app's URL matches its name: `/autoapply`, `/leadpursuit`, `/dreamlist`, `/tailorkit`; plus small fixes) come after yellow 1 and before red 2, so DreamList is built in the final look at its final address. Red 3's prompt came in Nov 27 (`docs/inputs/cold_email_prompt.md`). Read from auto-apply `bce7cd2`, leads-tracker `9073cb0` and resume-tailor `285d3bb` (all Nov 22 to 26, 2026).

Each feature's Status says what was built and, under "Since", what Phase 7 changed; the text below a Status is the plan as written.

## Yellow 1: a Discover stage in LeadPursuit (leads-tracker)

**Status:** built Nov 26 (PR `yellow-1-discover`). `/import` files each upload's rows in Discover under a day (today by default, first sheet only); the Discover tab at `/leads/discover` has the day tabs, a checkbox per row, and Keep or Dismiss, stored in the database; Keep runs /import's existing add-to-leads code. Not built here: "what's new since your last visit" in Find startups, and the DreamList openings, which wait for red 1. **Since (Phase 7):** it's at `/leadpursuit/discover`; `/import` became Discover's Import a list, with no preview (#36), so it and Duet's daily file (Phase 4b) are the two ways in; Find startups was removed (#42); dismissed rows are deleted at midnight (#67).

leads-tracker already covers most of yellow 1. `/import` reads the NYC Startup Leads columns exactly, and Find startups lists YC companies that are hiring. What's missing is a daily review queue, so the artifact stops being the place you work from.

| Piece | In leads-tracker today | To build |
| --- | --- | --- |
| Daily file | `/import` takes .xlsx, .csv or pasted rows with the artifact's 7 columns, previews, keeps LinkedIn search links, and reuses rows on re-import (`services/import_sheet.py`) | It reads the first sheet (`wb.worksheets[0]`). Keep that: one Excel file per upload, one sheet. Record the day each upload belongs to (today by default), so Discover can group rows by day |
| Startups | Find startups: YC's hiring list from the yc-oss mirror, cached 12 h, with filters; Add to leads makes a company card (`services/startup_search.py`) | Show what's new since your last visit, and, after the merge, each company's openings from DreamList's imported files (red 1) |
| People | Typed in or imported; LinkedIn links tidied (`services/linkedin.py`) | Nothing automatic. The artifact can't hold real LinkedIn links, so Claude's daily chat file stays the source of people, through `/import` |
| Review | Company cards under To reach out; Not interested removes one | A Discover tab with the artifact's day tabs and checkboxes, stored in the database: Keep (makes the company card or lead) and Dismiss |

**Steps:**

1. Make `/import` record the day each single-sheet upload belongs to; add a test that two uploads on different days stay separate.
2. Add `DiscoveryRun` and `Candidate` tables. Flask-Migrate is already initialised in `app.py`, so create a `migrations/` folder and use it instead of growing `db_upgrade.py`.
3. Build the Discover tab; Keep calls the existing Add to leads code.

**Done when:** a day's file imports in one upload, the Discover tab shows that day's rows with checkboxes that survive a reload, and Keep puts the company on the board.

## Red 1: Openings import (Excel) for your target companies

**Status:** done Nov 27 (PR #27, migration `0005_targets` live). Omkar checked it live: the 20 target companies uploaded, a test openings file put its target-company roles under Saved with the skips listed, and a second import added nothing. DreamList's Target companies page takes the list as an .xlsx (company, careers_url, notes; first sheet; re-uploading updates) or one at a time, and shows each careers page's ATS. Import openings takes a day's .xlsx (company, role, location, link, date posted; first sheet) and puts each new opening at a target company under Saved; rows for other companies, and roles AutoApply's title, US-location or experience rules would pass on (AutoApply offers them as `role_skip_reason`), are skipped with the reason; importing the same file again adds nothing. The list is a flag on the suite's companies (`is_target`, migration `0005_targets`), so AutoApply's new `target-company` rule reads it straight from core at the start of every pass and logs each skip in the run's decisions. A posting's `created_at` is its first-seen date and `closed_at` is set while its card is Closed. Not built: the scraper (later, per below), and the Discover tie-in (yellow 1's "openings from DreamList's imported files"). Done when: met in `tests/test_red1_openings.py` and confirmed on the Mac on Nov 27. **Since (Phase 7):** Duet's openings come in by themselves (Red 1b), and new openings go under To apply, which "Saved" was renamed (#98).

For now there's no scraper. Claude Duet, or you, makes a dated .xlsx of openings at a short list of companies you apply to by hand, mostly big tech (one row per opening: company, role, location, link, date posted), and DreamList imports it the same way LeadPursuit's /import works. Those openings go only to DreamList. Automation never touches these companies; it keeps applying hourly to everything else.

**Two lanes, never mixed:**

|  | Automated lane | Manual lane |
| --- | --- | --- |
| Companies | Everything not on your target list | Your target list |
| Finds jobs | auto-apply sources, hourly (Tsenta feed, Simplify, JobRight) | A daily .xlsx from Claude Duet or you, imported |
| Applies | Tsenta, hourly from 6 AM to 11 PM | You, on the company's own site, with a tailored resume |
| Recorded in | auto-apply's History and auto-apply runs | DreamList (red 2) |

**The guard that keeps them apart:** the target list also feeds auto-apply's never-apply rule in `automation/filters.py`. A target company that turns up in Tsenta's feed is skipped with its reason logged, so the automation can't submit an application you meant to make yourself.

**Where it lives:** DreamList, the new app in red 2. It owns the target-company list (name, careers URL, detected ATS) and the openings imported for it, with `first_seen_at` and `closed_at` on each opening. LeadPursuit keeps Find startups and Import for leads; DreamList's import is only for companies you apply to by hand. You load the target list the same way: an .xlsx upload (columns company, careers\_url, notes; first sheet only), where re-uploading updates companies instead of duplicating them. Both DreamList imports take .xlsx by default.

**Later, if you add a scraper:** most big tech companies run their own careers sites rather than Greenhouse, Lever or Ashby, so it would need three kinds of adapter:

1. Workday's JSON search, which auto-apply's description fetcher already reads.
2. Greenhouse, Lever and Ashby public JSON for any mid-size targets ([Greenhouse](https://developers.greenhouse.io/job-board), [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api)).
3. One adapter per custom careers site, using Playwright as auto-apply already does. Keep the list short, poll once a day, and check each site's terms.

On import, apply auto-apply's title keywords, US-location and experience rules, so the list only shows roles you'd actually apply to.

**Done when:** a day's .xlsx puts its target-company openings under Saved, with no duplicates on re-import, and the next auto-apply run logs those companies as skipped.

### Red 1b: Duet adds openings each day (Phase 7, #40)

**Status:** built Nov 28 (PR #80; no migration). Duet's test file (`openings/2026-11-28.json`, 28 openings at Databricks, Google, Meta and Microsoft) parsed and imported cleanly into a throwaway database through the new code, and a second check added nothing. Duet's prompt also rules out Senior and PhD roles. The worker's side is `apps/dreamlist/inbox.py`, reading through `core/github_inbox.py` (DreamList can't import LeadPursuit's inbox), and records each file by path and sha in `instance/openings_inbox.json`. Agreed with Omkar on #40. Like Phase 4b for leads: Claude Duet saves each day's openings at your target companies, and DreamList imports them with no download or upload by you.

**Duet's side.** Duet runs at 9 AM (with, or beside, its 9 AM leads task) and saves `openings/YYYY-MM-DD.json` to the private repo `omkar3602/ascend-inbox` (`leads-inbox` until #81), next to the leads in `leads/` (`inbox/` until #81). Duet can't reach the Mac, so your target list (names and careers pages, from `docs/inputs/targets.xlsx`) lives in Duet's prompt; when the list changes in DreamList, update the prompt too.

**The file.** JSON, with Import openings' five columns (since #81 the leads file has this same shape: `{"rows": [...]}`, short lowercase keys):

```json
{"rows": [
  {"company": "Stripe", "role": "Software Engineer, Backend", "location": "New York, NY",
   "link": "https://stripe.com/jobs/listing/software-engineer-backend/6543210", "date_posted": "2026-11-27"}
]}
```

- `company` (required): spelled as on the target list; other companies are skipped.
- `role` (required): the posting's title.
- `location`: city and state, or Remote; AutoApply's US-location rule still applies.
- `link`: the posting's own page, not a search page. The same link twice is the same card, so this is what stops duplicates.
- `date_posted`: `YYYY-MM-DD`, blank if the careers page doesn't show it.
- Every opening currently listed that fits your roles, not just new ones: DreamList adds only those it hasn't seen (by link), so re-listing is harmless and a missed day loses nothing. A day with none is `{"rows": []}`, so you can tell Duet ran.

**The worker's side.** The same daily check as the leads inbox, at 9:55 AM New York time (`LEADS_INBOX_AT`; 10 AM until #79), with the same read-only token: it lists `openings/`, imports each new file through Import openings' code (`apps/dreamlist/imports.py`: target companies only, AutoApply's role rules, no duplicates), and records each file by path and git sha so nothing imports twice; a rewritten file imports again and adds only new openings. A Mac asleep at 9:55 checks on waking. New openings go under To apply (Saved until #98) and are counted in the 10 AM summary (a push of their own until #79). A file it can't read gets one push and stays flagged until fixed. DreamList's board shows the last check, like Discover's inbox line.

**Order:** this entry; then Duet's side is tested (one real `openings/` file, parsed by the import code without saving anything); then the code. One PR, which closes #40.

**Done when:** a day's Duet openings appear under To apply (Saved until #98) with no download or upload by you, with no duplicates.

### Red 1c: a Chrome extension adds an opening from its page (Phase 7, #39)

**Status:** built Nov 28 on branch `p7-description-reader`, with #107 (the shared description reader in `core`), by Omkar's choice one PR for both; not merged yet. No migration. Changed Dec 1 at Omkar's request: opening it saves nothing; it shows what it read in a form to edit, and Save saves it.

On a posting's page in Chrome on the Mac, click Ascend's toolbar button, check or edit what it read, and Save: the opening goes on the DreamList board under To apply (called Saved until #98), with its job description, so Tailor resume has the real posting to work from. Today openings come from Duet's file or the Add an opening form, and neither usually has a description: on Nov 28 none of the 28 cards on the board had one.

**What posting pages give us.** Checked Nov 28 by opening one posting each at 13 places. Seven carry the standard JobPosting data (Meta, Microsoft, NVIDIA's Workday, Adobe, Capital One, Snowflake, Ashby); six don't (Amazon, Databricks, Google, Apple, Airbnb, Greenhouse). Every one has the role in `og:title`, some with the company added on the end. The page heading alone isn't safe: Google's says "Job Details" and Microsoft's "Single Position". JobPosting's company isn't always safe either: NVIDIA's says "DE01 NVIDIA Germany". Not checked: Stripe and Uber (the listing didn't load), Netflix (no posting page opened), and the targets not named here.

**The extension** (`extensions/dreamlist/`, Manifest V3, no build step, loaded unpacked; since #167 the DreamList tab of the one Ascend extension, `extensions/ascend/`):

- Permissions: `activeTab` and `scripting` (it can read a page only when you click, only that tab) and `http://127.0.0.1:8000/*`. It runs on the Mac only.
- On a click it collects the link, the page title, `og:title`, the site's name, headings, JobPosting data, any text you selected, and the page's text and HTML without its scripts and form fields, and sends them to Ascend, which keeps only the opening. It decides nothing itself: Ascend reads the page, so a fix for a site is Python with a test, and needs no extension reload.
- The popup is a form with what was read: company, role, location, date posted, link and job description, all editable. Nothing is saved until Save to DreamList; then it says so, with Open card and Undo. What couldn't be read is said above the form. If the opening is already in Applications, it says under which stage, the form has the card's own details (blanks filled in from the page), and Save changes changes the card; its stage stays. Chrome closes the popup when you click outside it, so unsaved edits are kept in the browser for that posting, for an hour, and come back (Start over drops them). If Ascend isn't running, it says so.
- On LinkedIn it reads nothing: LinkedIn bans extensions that scrape or copy its pages and may restrict the account. The popup asks you to open the company's own posting, or paste the details into the form.

**Ascend's side:**

- `POST /dreamlist/clip/read` (JSON only), which saves nothing, and `/save`, plus Undo, which removes only a card that Save made. The address that saved on a click (`/dreamlist/clip`) is gone. Requests from a website's origin are refused, so no page you visit can add cards.
- `apps/dreamlist/page_reader.py`, page data in, opening out:
  - Company: the target company whose careers page this is (host without `www.`, and the path too for Google); then JobPosting's; then the name in a Greenhouse, Lever or Ashby link; then the site's name.
  - Role: the feed's, then JobPosting's title, then `og:title`, with the company's name trimmed off the end.
  - Location and date posted: the feed's, then JobPosting's, or blank.
  - Description: text you selected before clicking; else #107's reader: the job site's official feed, found from the link (Ascend asks the job site for that job; nothing about you is sent), then the page's text as sent by the extension, and nothing if neither passes its quality check. Never JobPosting's: Microsoft's stops partway (2,250 and 1,295 characters on two postings, one ending mid-list) and Meta's keeps responsibilities and qualifications in separate fields. No AI model. The popup shows its length and where it came from, and it can be edited or pasted.
  - A feed's role, location and date are used when there is one. Its company isn't: it's often only the name in the link.
  - JobPosting data is used only when its title is on the page: sites that change jobs without reloading leave the last job's behind.
- The same opening is one card, whichever way it came in. `board.add_opening` compares links cleaned up: no `www.`, `#...`, trailing slash or tracking (`utm_*`, `gh_src`, ...), and no query at all when the path already has the job's number. Discover (Duet's openings, #112) and LeadPursuit's + DreamList (#131) match links the same way. An opening waiting in Discover is kept by Save, and Undo puts it back. Duet's import and Add an opening fill in an existing card's blank description, location and date and overwrite nothing; only Save changes does, with what the form shows.
- AutoApply's role rules don't apply: saving is your choice, as with Add an opening.
- A company that isn't on the target list is still saved. The popup says AutoApply may apply there too, with an "Add to target companies" button.

**Out of scope:** filling in application forms, the phone, marking a card Applied, the Chrome Web Store, descriptions for the cards already on the board (opening it on their postings and saving fills them in), and postings inside another site's frame that have no feed.

**Order:** #107; this entry; then `page_reader.py` with saved pages from the sites above as fixtures; then the endpoint and link matching; then the extension, tried in Chrome against `tools/preview.py`. On the Mac after merging: `git pull`, `./ascend restart`, then once in `chrome://extensions`: Developer mode, Load unpacked, `extensions/dreamlist` (`extensions/ascend` since #167).

**Done when:** on a posting page the extension shows its role, company, link and description (when the page or its feed has one) to check and edit, nothing is saved until Save puts it on the DreamList board, and a second Save, or Duet listing the same link, adds nothing.

## Red 2: DreamList, the Manual Application Tracker

**Status:** done Nov 27 (PR #26, migration `0004_dreamlist` live). Omkar checked it live: a target-company opening went from Saved through Tailor resume to Applied with its resume attached, and its card listed the company's LeadPursuit contacts. The board at `/dreamlist` follows the mockup: stages as columns on the laptop (drag a card to move it), one stage at a time behind chips on the phone. Built after Phase 3, so a card is the suite's application with channel "manual" on a job posting (no separate `ManualApplication` table), with when you applied, the tailored resume you sent, a referral and notes; `application_activities` (migration `0004_dreamlist`) logs every move. "Tailor resume" opens TailorKit with the posting's description filled in and ties the run to the posting; "I applied" attaches the newest finished resume. The card page lists the company's LeadPursuit contacts (LeadPursuit offers them through `core.web.provide`, so neither app imports the other), and LeadPursuit's company page links back to the card. An Applied card gets a nudge tag after 14 quiet days; Today counts roles to apply to, applications sent and nudges due. Openings are added by hand until red 1's import and target list; the "AutoApply skips your target list" banner comes with red 1's guard. Done when: met in `tests/test_dreamlist.py` and confirmed on the Mac on Nov 27. **Since (Phase 7, #98):** five stages (To apply, Applied, Interviewing, Offer, Closed; migration `0007_dreamlist_stages`) on LeadPursuit's own board, moved by six-dot handles; Tailor resume leaves the card under To apply; the target-list note is on the Target companies page.

DreamList is a separate fourth app for applications you submit yourself to your dream companies. Keeping it its own app makes the split explicit: everything in AutoApply was submitted by automation, and everything in DreamList by you.

**How it's built:** a new app folder, `apps/dreamlist`, inside `ascend/` on the shared stack (Flask, Flask-SQLAlchemy, Jinja with vanilla JS), served at `/dream` by the one app and launchd script from Phase 1. Copy LeadPursuit's board, drawer, history and live-refresh code (`templates/leads/`, `static/js/leads.js`) as the starting point, and use Flask-Migrate from day one. Each card links to LeadPursuit's company page, matched on LeadPursuit's normalised company name, so you can see your referral contacts there.

|  | Leads board (exists) | DreamList board (to build) |
| --- | --- | --- |
| Card | A person at a company | One role you are applying to by hand |
| Stages | To reach out, Contacted, Follow up, Replied, Interviewing, Closed | Saved, Tailoring, Applied, Assessment, Interviewing, Offer, Closed |
| History | `lead_activities` | `application_activities`, same shape |
| Follow-up | 7 days after your last message | Optional nudge if Applied hasn't moved in 14 days |
| Links | Company, openings | Company, the opening, the tailored resume, a referral lead |

**One card's path:**

1. A new opening from red 1, or one you paste in, becomes a card under Saved.
2. "Tailor resume" opens TailorKit's Resume tab with the job description filled in; the card moves to Tailoring and keeps a link to that run.
3. After you submit on the company's site, "I applied" moves it to Applied and records the date.
4. You drag it through Assessment, Interviewing, Offer or Closed; every move is logged.

**Data:** a `ManualApplication` table (company, opening, stage, applied date, resume run id, optional referral contact) and an activity table modelled on `LeadActivity`. After the merge, both lanes become one `Application` table with `channel` set to manual or auto. That lets you compare response rates for manual and automated applications side by side.

**Done when:** a target-company opening goes from Saved to Applied with its tailored resume attached, and its card links to that company's contacts in LeadPursuit.

## Red 3: TailorKit with two tabs, Resume and Reachout

**Status:** done Nov 27 (PR #29). Omkar checked it live: a lead's Write reachout drafted a message from base-resume facts only, and "Sent it? Log in LeadPursuit" moved the lead to Contacted with the message and prompt version in its history. The prompt: `prompts/reachout.md` is Omkar's cold-email prompt (`docs/inputs/cold_email_prompt.md`, read line by line; nothing in it invented experience or overrode the rules) fitted to this tab. Kept: the 2 or 3 real needs from the posting, ONE resume bullet, the opening line that ties them, the fixed "redirect me to the relevant recruiter" paragraph, the subject line, under 120 words, no AI-sounding phrases. Changed: no web search (the model has none), so the job description is the thread and the company-news angle and its verification flag are dropped rather than invented; "Strategy & Ops" is dropped (the candidate is an engineer); a shorter LinkedIn-note version; the sign-off uses the base resume's contact links, which are now sent with the facts. Tried against the live model with the real base resume on Nov 27: a 99-word email and a 214-character note, each using one real bullet. Built: the Resume / Reachout / Base resume tab bar; the `prompts/tailor.md` fix (skills limited to ones the base resume shows; a missing must-have is named in the changes instead); `ReachoutDraft` (subject, body, word count, facts used) through `llm.complete_json`; the Reachout tab after its mockup (a LeadPursuit lead's "Write reachout" fills in who it's to; pick a tailoring run or paste a description; LinkedIn note or email; tone), with facts taken only from the base resume, never a tailored one; drafts saved next to the run in `instance/outputs/`; each draft records the prompt's commit, and "Sent it? Log in LeadPursuit" logs it as "You messaged them" with that commit (LeadPursuit offers `lead` and `log_outreach`, so neither app imports the other). Not done: Azure strict structured outputs (the optional upgrade).

resume-tailor becomes TailorKit, with two tabs: **Resume** (today's tailoring app, unchanged) and **Reachout** (the new generator). Both tabs share the same job description, the Azure OpenAI client and the Markdown prompt files. LeadPursuit stays AI-free; its AI drafting and Gmail code were removed on Nov 20.

| Tab | Does | Built from |
| --- | --- | --- |
| Resume | Base resume, tailoring, one-page PDF and .docx, revisions, history | Today's resume-tailor pages, moved under `/resume` inside the app |
| Reachout | A LinkedIn note or email for one person about one role, copy-ready | New: a prompt per channel (`prompts/reachout_linkedin.md`, `prompts/reachout_email.md`, one `reachout.md` until #75) and their message templates in `prompts/templates/`, a `ReachoutDraft` schema, and the same `services/llm.py` helper |

**Rename to TailorKit:** Phase 1 does this when it moves resume-tailor into `apps/tailorkit`, and the one launchd script replaces `./resumetailor`. The Resume tab keeps working at `/resume`. TailorKit is also where DreamList cards send you for "Tailor resume", and LeadPursuit leads for "Write reachout".

**Steps:**

1. Add a top-level tab bar to `templates/base.html`: Resume, which holds today's pages, and Reachout.
2. Read the Instagram prompt line by line; drop anything that invents experience or tells the model to ignore rules. Save it as `prompts/reachout.md`. Prompts there are re-read on every call, and git keeps each version.
3. Add a `ReachoutDraft` model to `services/schema.py` (subject, body, word count, facts used), called through `services/llm.py`.
4. The Reachout tab takes a job (pick a past tailoring run, or paste a description), plus recipient name, title, channel (LinkedIn note or email) and message (quick chat or referral; a tone until #75). Runs save next to resume runs in `instance/outputs/`, so a job's resume and messages stay together.
5. After sending by hand, log it in LeadPursuit with "You messaged them" and note the prompt's commit id. Reply rates per prompt version then come straight from `lead_activities`.

**Upgrade while there:** `llm.py` asks Azure for `json_object` mode, then validates and repairs. Azure supports strict [structured outputs](https://learn.microsoft.com/azure/ai-foundry/openai/how-to/structured-outputs) with a JSON schema, which removes the repair round-trip.

**Fix before outreach quotes your resume:** `prompts/tailor.md` tells the model to add 80% of the posting's required skills and 70% of the preferred ones, even ones your base resume doesn't support. `enforce_facts` restores titles, companies and dates, but not skills or bullets. An outreach message that repeats those claims puts them in front of a recruiter twice. Limit added skills to ones you have actually used.

**Done when:** a lead's "Write reachout" produces a LinkedIn note or email that uses only facts from the base resume, and "Sent it? Log in LeadPursuit" moves the lead to Contacted with the message and the prompt's version in its history. (Added Nov 27; red 3 had no line of its own. Met in `tests/test_reachout.py` and on the Mac on Nov 27. Not built: the optional strict structured outputs upgrade above.)

**Sending volume:** deliverability guides put safe cold outreach at 30 to 50 emails a day from a warmed inbox, well below Gmail's 500 a day.

## Item 4: login and BYOK, after the testing gate

The hard part of login isn't the sign-in screen. It's that every secret and session in the suite today belongs to one person on one Mac. Each of them must become per-user before a second person signs in.

**Testing gate** (all must pass first):

- [ ] Yellow 1 to red 3 have run for 2 weeks of daily use with no manual database fixes
- [ ] Every test passes in CI on every pull request (706 on Nov 26: AutoApply 568, LeadPursuit 72, TailorKit 38, suite-level 28; the count only goes up)
- [ ] Re-running any day's sync, import or apply pass creates no duplicates
- [ ] The migration plan is done: one app, Postgres, Alembic migrations, a worker process

**What is single-user today:**

| Secret or session | Where it lives now | Per-user version |
| --- | --- | --- |
| Tsenta sign-in | `instance/tsenta_oauth.json` | One encrypted token row per user |
| JobRight login | A Playwright Chrome profile in `browser_profiles/jobright/` | Hard to host for others; drop JobRight for other users, or keep it to you |
| Azure OpenAI key | the root `.env` | BYOK: each user's endpoint, key and deployment, encrypted |
| Base resume | `apps/tailorkit/instance/base_resume/` | One resume library per user in the file store |
| Push notifications | the VAPID key in `apps/autoapply/instance/`, subscriptions in Postgres | Subscriptions tied to a user |
| Hosting | Your Mac, reached over Tailscale | A server with Chrome for Playwright and LibreOffice for PDFs |

**Login:** Google sign-in with [Authlib](https://docs.authlib.org/en/1.7.1/oauth2/client/web/flask.html) and Flask-Login, asking only for openid, email and profile. Add `user_id` to every table, with Postgres [row-level security](https://aws.amazon.com/blogs/database/multi-tenant-data-isolation-with-postgresql-row-level-security) (FORCE on) as the backstop behind app-level filtering.

**BYOK:**

1. The settings page takes provider and key (Azure endpoint, key and deployment; or OpenAI, Anthropic, OpenRouter), makes one test call, and afterwards shows only the last 4 characters.
2. Encrypt with envelope encryption: a fresh AES-GCM data key per secret, wrapped by a master key in Azure Key Vault. A managed vault such as WorkOS Vault is the alternative.
3. Generalise TailorKit's `get_client()` to take the user's credentials. The rest of `llm.py` stays as it is.
4. Never log keys; the existing `.env` pattern stays for your own instance.

**Gmail:** none of the apps uses Gmail now, so Google's restricted-scope review only comes back if outreach starts sending. If it does, `gmail.send` needs verification only; drafts or inbox reading add a yearly CASA audit once past 100 users.
