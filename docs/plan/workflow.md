# Ascend: Daily Workflow & Build Plan

Nov 26, 2026 · @Omkar Jahagirdar

## Original drawing

The hand-drawn daily workflow this doc is based on. The tables below use the drawing's names; see Name changes for the final app names. The lanes describe the drawing; what runs now is in `docs/automations.md`.

&#91;image: Hand-drawn daily workflow: Auto-Apply to Tsenta hourly; Claude Artifact to Leads Tracker to Reachout; Openings Scraper to Applications Tracker to Manual Apply; Resume Tailor and Reachout Generator; notes yellow 1, red 1 to 3, and item 4\]

## Daily workflow

Three lanes run every day: an hourly auto-apply lane, an outreach lane and a manual-apply lane. Resume Tailor serves the outreach and manual-apply lanes.

**Lane 1: Auto-apply (every hour, 6 AM to 11 PM)**

1. Auto-Apply (in-house) runs every hour from 6 AM to 11 PM.
2. Tsenta (third-party) sends the tailored applications.

**Lane 2: Outreach**

1. Claude Artifact (Claude Duet) \[yellow star, 1\] produces the day's leads as an Excel file.
2. The Excel file is loaded into Leads Tracker (in-house).
3. Leads Tracker passes each lead on to Reachout.
4. Reachout Generator (in-house, Azure API) \[red star, 3\] writes the message, and Resume Tailor supplies the resume.

**Lane 3: Manual apply**

1. Openings Scraper (maybe Claude Duet) \[red star, 1\] scrapes openings from the user's company list.
2. Its Excel file is loaded into Manual Application Tracker (in-house) \[red star, 2\].
3. Manual Application Tracker passes each opening on to Manual Apply.
4. Resume Tailor (in-house, Azure API) supplies the tailored resume for each manual application.

**Components**

| Component | Built by | Marker | Feeds into | Link |
| --- | --- | --- | --- | --- |
| Auto-Apply | In-house |  | Tsenta, hourly 6 AM to 11 PM | `apps/autoapply` (was [auto-apply](https://github.com/omkar3602/auto-apply)) |
| Tsenta | Third-party |  | Sends tailored applications | [tsenta.com](https://tsenta.com) |
| Claude Artifact | Claude Duet | Yellow star, 1 | Leads Tracker (Excel file) | [NYC Startup Leads](https://claude.ai/artifact/TWWsVGSSjccsBWrj3vRfZ7) (Actual LinkedIn links are not added to the artifact due to guardrails, so Claude generates a file every day with the links in the chat) |
| Leads Tracker | In-house |  | Reachout | `apps/leadpursuit` (was [leads-tracker](https://github.com/omkar3602/leads-tracker)) |
| Reachout Generator | In-house, Azure API | Red star, 3 | Reachout | Built: TailorKit's Reachout tab |
| Resume Tailor | In-house, Azure API |  | Reachout and Manual Apply | `apps/tailorkit` (was [resume-tailor](https://github.com/omkar3602/resume-tailor)) |
| Openings Scraper | Claude Duet | Red star, 1 | Manual Application Tracker (a daily JSON file) | Built: Duet's openings (Red 1b) |
| Manual Application Tracker | In-house | Red star, 2 | Manual Apply | Built: DreamList |

## Name changes

The drawing's boxes become four apps in one suite, Ascend, with final names (agreed Nov 26, 2026). As built they share one repo (`ascend`) and one script (`./ascend`), each in `apps/<name>`.

| In the drawing | Final app | Name in the plan | What changes |
| --- | --- | --- | --- |
| Auto-Apply | AutoApply | `autoapply`, `./autoapply` | Nothing; target companies go on its never-apply list |
| Leads Tracker, Claude Artifact intake | LeadPursuit | `leadpursuit`, `./leadpursuit` | Renamed from leads-tracker (script `./emailsender`); adds the Discover stage |
| Manual Application Tracker (was Applications Tracker), Openings Scraper | DreamList | `dreamlist`, `./dreamlist` | New app for target companies you apply to by hand |
| Resume Tailor, Reachout Generator | TailorKit | `tailorkit`, `./tailorkit` | Renamed from resume-tailor (script `./resumetailor`); two tabs, Resume and Reachout |
| Whole suite (was Job Search Suite) | Ascend | `ascend/` | Name for the whole suite: the monorepo, the installed app and the sidebar title |

## Annotations

Yellow 1 and red 1 are one job done in order: move the Claude artifact into LeadPursuit first, then give DreamList the same .xlsx import for openings, with no scraper for now. Item 4 waits until everything above has passed testing.

| Marker | Note as written | Applies to | What it means | Status |
| --- | --- | --- | --- | --- |
| Yellow 1 | "Can ask Claude to maybe add to my website. Maybe add new stage to LEADS TRACKER." | Claude Artifact | Bring the daily lead artifact into your website as a new stage of Leads Tracker | Built Nov 26: the Discover tab in LeadPursuit |
| Red 1 | "Let's do yellow 1 first and use similar architecture." | Openings Scraper | Ship yellow 1 first, then bring openings into DreamList the same way, as an .xlsx import with no scraper for now, for target companies applied to by hand | Built Nov 27; Duet's openings come in by themselves since Nov 28 (Red 1b) |
| Red 2 | "Todo: make like the LEADS TRACKER." | Manual Application Tracker | A board for applications you submit by hand, built like the Leads Tracker and kept apart from automated applications | Built Nov 27: DreamList |
| Red 3 | "Use the Claude prompt (found on Instagram)." | Reachout Generator | Generate messages from that prompt | Built Nov 27: TailorKit's Reachout tab |
| 4 | "Login feature and BYOK (bring your own key). Only after thorough testing." | Whole suite | User accounts plus users' own LLM keys, gated on testing | Not started |

The Build plan tab covers how to implement each row. The Suite decision tab answers whether this should become one app or several, and the Migration plan tab covers merging them.
