> **Now part of Ascend** (Phase 1, Nov 2026): this app is TailorKit, served at `/resume` by the one app in the repo root. Start it with `./ascend` from the repo root and keep secrets in the root `.env`; run tools and tests from the repo root. Sections below about `./resumetailor`, its own venv, port 8002 and URL_PREFIX describe the setup before the merge.

# Resume Tailor

The third app in the job-automation suite, next to [auto-apply](../auto-apply)
(applying) and [leads-tracker](../leads-tracker) (lead tracking). It takes your
base resume (the Software Engineer one), a job description and your own instructions, and turns
them into a **one-page PDF** tailored to that job. Use the PDF to apply by
hand.

Lightweight on purpose: no database, no background service beyond the web
app itself. Flask, Jinja, an **Azure OpenAI** deployment for the model (billed
to your Azure credits), **python-docx** for the Word file and
**LibreOffice** to turn it into the PDF. The output copies your base resume's
layout (Calibri, centered name, uppercase section rules, right-aligned
dates), so a tailored resume looks like your own.

## How a resume gets made

1. **Read the base resume (once per PDF).** `pdfplumber` pulls the text out
   with bold words marked as `**...**`. The model then structures it
   (`prompts/extract.md`). The result is cached as `base.json` beside the PDF
   and re-read only if the PDF changes. **Resume → Base resume: Manage → Check how it's
   read** renders that structured copy with no tailoring, so you can compare
   it with the original.
2. **Tailor** (`prompts/tailor.md`). One call with the base resume, the job
   description and your instructions returns the full tailored resume, the
   company and role, and a list of what changed.
3. **Hold it to the facts** (`services/tailor.py: enforce_facts`). Your name,
   contact line, education, and every job's title, company, dates and
   location are restored from the base resume. A job that isn't in the base
   is removed. Bullets, skills, projects and their order are the parts that
   can change.
4. **Build the Word file and fit one page** (`services/document.py`). Write
   `resume.docx`, convert it to PDF with LibreOffice, and count the pages.
   Consecutive roles at the same company are grouped under it, like
   JPMorgan on your base resume. If it runs over, the model is told what spilled onto
   page two and trims (`prompts/shorten.md`), up to 3 passes. Tighter spacing,
   then slightly smaller type, are the last resort. Every step is listed under "Fitting
   and checks" on the result page.
5. **Revise.** Under a finished resume, describe what to change. That makes a
   new version from the current one, still held to the base resume's facts.

Each run is a folder in `instance/outputs/<id>/` holding `job.json`,
`base.json`, `resume.json`, `resume.docx` and `resume.pdf`. The History list
reads those folders. Downloads are named `Your_Name_Company.pdf`, and the
Word original (`Your_Name_Company.docx`) is downloadable too. The PDF is
converted from that same .docx, so the two match.

## The prompts

They're plain Markdown in [`prompts/`](prompts/) and are re-read on every
call, so an edit takes effect on the next resume without a restart.

| File | Used for |
|---|---|
| [`prompts/tailor.md`](prompts/tailor.md) | The main system prompt: the honesty rules, how to rework bullets, skills and bold, the one-page budget, and what to report back |
| [`prompts/shorten.md`](prompts/shorten.md) | Trimming a draft that ran past one page |
| [`prompts/extract.md`](prompts/extract.md) | Turning a base resume PDF's text into structured JSON, verbatim |

The JSON shape every call returns is in `services/schema.py`.

## Setup

Needs **Python 3.12** (Homebrew) and **LibreOffice**
(`brew install --cask libreoffice`; set `SOFFICE` in `.env` if it isn't at
`/Applications/LibreOffice.app/Contents/MacOS/soffice`).

```bash
cd resume-tailor
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # add your Azure endpoint and key
```

`.env`:

| Key | |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | required: your Foundry resource's endpoint, e.g. `https://<resource>.openai.azure.com/` (with or without `/openai/v1`) |
| `AZURE_OPENAI_API_KEY` | required: that resource's key |
| `AZURE_OPENAI_DEPLOYMENT` | optional: the deployment's name in Foundry, default `gpt-6.1-sol` |

### Azure deployment

1. In [ai.azure.com](https://ai.azure.com), create a Foundry project on your
   subscription (if a region is "disallowed", try Sweden Central or East US 2).
2. **Models → gpt-6.1-sol → Deploy → Global Standard.** The deployment's name
   goes in `AZURE_OPENAI_DEPLOYMENT` if you change it from `gpt-6.1-sol`.
3. Copy the endpoint and key from the project's overview page into `.env`.
4. Check the connection (one tiny call):
   `.venv/bin/python -m services.llm` should print `Connected: True`.

Calls use the `/openai/v1` endpoint with `max_completion_tokens`; if the
deployment rejects `temperature` (reasoning models only take the default),
the app drops it automatically.

## Run

```bash
./resumetailor start      # launchd service on http://localhost:8002
./resumetailor restart    # after code or .env changes
./resumetailor status | logs | stop
./resumetailor serve      # phone access: tailscale serve --set-path=/resume 8002
```

On the tailnet it lives at `https://<your-mac>.<tailnet>.ts.net/resume`,
beside auto-apply at `/` and leads-tracker at `/leads`.

## Base resume

There is one base resume: the Software Engineer resume, at
`instance/base_resume/<file>.pdf`. Every tailored resume starts from it.
The Resume tab names it under "Tailor a resume"; **Manage** there opens
its page, which shows it and lets you replace the PDF. It's a
copy of the one in leads-tracker's library, so replacing one doesn't replace
the other.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

No network and no key needed, and they use a fictional candidate in a
temporary instance folder. The model calls are stubbed. LibreOffice PDF
conversions are real, and those tests are skipped if LibreOffice is missing.
