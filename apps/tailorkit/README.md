# TailorKit

Part of [Ascend](../../README.md): its pages are under `/tailorkit`, with two tabs, **Resume** and **Reachout**. Setup,
`./ascend` and the one `.env` are described in the root README. Paths below are from this folder; run tests from
the repo root.

The Resume tab takes your
base resume (shown as Default), a job description and your own instructions, and turns
them into a **one-page PDF** tailored to that job. Use the PDF to apply by
hand. The Reachout tab drafts a LinkedIn note or email to one person about one role, using only facts
from the base resume; you send it yourself.

It uses an **Azure OpenAI** deployment for the model (billed
to your Azure credits), **python-docx** for the Word file and
**LibreOffice** to turn it into the PDF. The output copies your base resume's
layout (Calibri, centered name, uppercase section rules, right-aligned
dates), so a tailored resume looks like your own. The website queues a run and the worker runs it.

## How a resume gets made

1. **Read the base resume (once per PDF).** `pdfplumber` pulls the text out
   with bold words marked as `**...**`. The model then structures it
   (`prompts/extract.md`). The result is cached as `base.json` beside the PDF
   and re-read only if the PDF changes. **Resume → Base resume: Manage → Check how it's
   read** renders that structured copy with no tailoring, so you can compare
   it with the original.
2. **Tailor** (`prompts/resume_tailor.md`). One call with the base resume, the job
   description and your instructions returns the full tailored resume, the
   company and role, and a list of what changed, including everything the base
   resume doesn't have.
3. **Hold it to the facts** (`services/tailor.py: enforce_facts`). Your name,
   contact line, education, and every job's title, company, dates and
   location are restored from the base resume. A job that isn't in the base
   is removed. Bullets, skills, projects and their order are the parts that
   can change.
4. **Build the Word file and fit one page** (`services/document.py`). Write
   `resume.docx`, convert it to PDF with LibreOffice, and count the pages.
   Consecutive roles at the same company are grouped under it. If it runs over, the model is told what spilled onto
   page two and trims (`prompts/shorten.md`), up to 3 passes. Tighter spacing,
   then slightly smaller type, are the last resort. Every step is listed under "Fitting
   and checks" on the result page.
5. **Revise.** Under a finished resume, describe what to change. That makes a
   new version from the current one, still held to the base resume's facts.

Each run is a folder in `instance/outputs/<id>/` holding `job.json`,
`base.json`, `resume.json`, `resume.docx` and `resume.pdf`. The History list
reads those folders; each run also has a `resume_versions` row in the suite's database, which is the
queue and lets other apps find it. Downloads are named `Your_Name_Company.pdf`, and the
Word original (`Your_Name_Company.docx`) is downloadable too. The PDF is
converted from that same .docx, so the two match.

## The prompts

They're plain Markdown in [`prompts/`](prompts/) and are re-read on every
call, so an edit takes effect on the next resume without a restart.

| File | Used for |
|---|---|
| [`prompts/resume_tailor.md`](prompts/resume_tailor.md) | The main system prompt: what may change or be added, how to rework bullets, skills and bold, the one-page budget, and what to report back (every bullet and metric the base doesn't have is listed as "Added, not in your base") |
| [`prompts/shorten.md`](prompts/shorten.md) | Trimming a draft that ran past one page |
| [`prompts/extract.md`](prompts/extract.md) | Turning a base resume PDF's text into structured JSON, verbatim |
| [`prompts/reachout_linkedin.md`](prompts/reachout_linkedin.md) | The Reachout tab's LinkedIn notes: how to fill in a template's blanks, and how far your instructions for one message may change it |
| [`prompts/templates/`](prompts/templates/) | The messages themselves: a quick chat (the default) and a referral, each for LinkedIn and email. `{my_name}` and `{booking_link}` come from Settings |
| [`prompts/reachout_email.md`](prompts/reachout_email.md) | The Reachout tab's emails: the same, for an email template |

The JSON shape every call returns is in `services/schema.py`.

## Setup

Besides the suite's own setup it needs **LibreOffice**
(`brew install --cask libreoffice`; set `SOFFICE` in `.env` if it isn't at
`/Applications/LibreOffice.app/Contents/MacOS/soffice`).

Its settings are in the one `.env` at the Ascend repo root: the TailorKit part of `.env.example` lists them
(`AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_API_KEY` are needed; the endpoint works with or without `/openai/v1`).

### Azure deployment

1. In [ai.azure.com](https://ai.azure.com), create a Foundry project on your
   subscription (if a region is "disallowed", try Sweden Central or East US 2).
2. **Models → gpt-6.1-sol → Deploy → Global Standard.** The deployment's name
   goes in `AZURE_OPENAI_DEPLOYMENT` if you change it from `gpt-6.1-sol`.
3. Copy the endpoint and key from the project's overview page into `.env`.
4. Check the connection (one tiny call), from the repo root:
   `.venv/bin/python -m apps.tailorkit.services.llm` should print `Connected: True`.

Calls use the `/openai/v1` endpoint with `max_completion_tokens`; if the
deployment rejects `temperature` (reasoning models only take the default),
the app drops it automatically.

## Base resume

There is one base resume, shown as **Default**, at
`instance/base_resume/<file>.pdf`. A tailored resume starts from it unless you pick another.

Resumes for one kind of job can sit beside it, in `instance/variants/`, named by how the
file ends: `..._Software_Engineer.pdf` (or `..._Backend_Engineer.pdf`), `..._Data_Engineer.pdf`,
`..._ML_AI_Engineer.pdf`.
Each one found is offered in the form's **Start from** dropdown, with its own projects to tick.
The first run that uses one reads it with the model, like the base resume. A revision stays
on the resume its first version started from. Reachout without a tailoring run uses the base resume.

With no variants, the Resume tab names the base resume under "Tailor a resume"; **Manage** there opens
its page, which shows it and lets you replace the PDF. It's the suite's only copy.

## Tests

From the repo root: `.venv/bin/python -m pytest -q apps/tailorkit/tests`

No network and no key needed, and they use a fictional candidate in a
temporary instance folder. The model calls are stubbed. LibreOffice PDF
conversions are real, and those tests are skipped if LibreOffice is missing.
