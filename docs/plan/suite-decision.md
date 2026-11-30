# Suite decision

## Verdict: one application that feels like a suite

Written Nov 26, before the merge ("today" below is then). It was built this way, except that each app still calls its own outside services (AutoApply Tsenta, TailorKit Azure), `prompts/` stayed in `apps/tailorkit/`, and the worker is `worker.py` rather than a `workers/` folder.

Yes, make it a suite called Ascend, and ship it as one application: a modular monolith with the apps in one menu and one shared core underneath. You already have the suite feel: three apps on one Tailscale hostname at `/`, `/leads` and `/resume`. What's missing is the shared part underneath.

- **The value is in the links between apps.** A company should show its leads, openings, tailored resumes and applications together. Today that would take three databases and a resume folder, with company names spelled differently in each.
- **One builder.** Three repos means three venvs (two Python versions), three launchd scripts, three `.env`-style configs and three test runs. That overhead is already visible after a week.
- **The suites you named share a core too.** Google Workspace and Microsoft 365 feel like separate apps, but they run on one identity, one file store and one directory. Copy that experience, not their deployment layout.
- **One exception:** background work (scrapers, Tsenta, Playwright, resume PDF builds) runs as a separate worker process from the same codebase, so a slow job never stalls the site.

## How the suite fits together

&#91;embedded content: suite architecture: 4 apps, 1 shared core, 5 outside services\]

Apps never call each other or an outside service directly. Everything goes through the core, which is what lets login and BYOK arrive later without touching each app.

## From workflow boxes to suite apps

The nine boxes map onto four apps: three existing repos, renamed where needed, and one new one. Manual and automated applications stay in separate apps, so they're never mixed.

| Suite app | Workflow boxes | Comes from |
| --- | --- | --- |
| AutoApply | Auto-Apply, Tsenta | auto-apply, as is, with DreamList's target companies on its never-apply list |
| LeadPursuit | Leads Tracker, Claude Artifact | leads-tracker, renamed, plus the Discover stage (yellow 1) |
| DreamList | Manual Application Tracker, Openings Scraper, Manual Apply | New app (red 1 and red 2) |
| TailorKit | Resume Tailor, Reachout Generator | resume-tailor, renamed, with two tabs: Resume (today's app) and Reachout (red 3) |

## Repo layout and when to split

Merge the four apps into one repo, keeping each app's routes, templates and services as they are:

```
ascend/
  core/            users, companies, job_postings, applications,
                   resume_versions, llm (from TailorKit), ats detection,
                   scheduler clock (from AutoApply)
  apps/
    autoapply/     swipe, history, hourly runs, Tsenta
    leadpursuit/   leads board, lead drawer, companies, Find startups, import
    dreamlist/     target companies, openings import, manual board
    tailorkit/     two tabs: resume (tailor, library, fitting) and reachout
  prompts/         resume_tailor.md, shorten.md, extract.md, reachout_linkedin.md, reachout_email.md, templates/
  workers/
  tests/
```

**One rule keeps it splittable:** an app may import from `core`, never from another app.

**Split a module into its own service only when** it needs a different runtime, scales differently from the web app, or someone else will own it. Playwright and LibreOffice are the likely first candidates once other users arrive.

## Market check

Tracker, resume and autofill bundles already exist, and several are free. Discovery and outreach are where this suite differs.

| Product | Core of the offer | What it lacks next to this suite |
| --- | --- | --- |
| [Teal](https://www.tealhq.com/post/careerflow-alternative) | CRM-style tracker fed by a Chrome extension across 40+ job boards; AI resume builder | No discovery from your own company list; no reachout drafting tied to your resume |
| [Huntr](https://huntr.co/blog/huntr-vs-teal) | Kanban tracker with a contact tracker and search metrics; autofill on the paid plan | Same gaps |
| [Simplify](https://resumly.ai/best/best-job-application-trackers) | Free autofill extension that logs every application it submits | Tracking follows autofill; little outreach |

If you ever offer this to other people, lead with what these lack: discovery from a company watchlist via ATS feeds, recruiter outreach with tracked replies, sponsorship-aware filters, and BYOK so users pay their own model costs. A free tracker alone won't win anyone over.
