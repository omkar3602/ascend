"""The Resume tab's three model calls (read a base resume, tailor, shorten) and the
one-page loop that ties tailoring to the Word/PDF render.

Prompts live in prompts/*.md and are re-read on every call.
"""
import json
import os
import re

from apps.tailorkit import config
from apps.tailorkit.services import document, llm, pdf_text
from apps.tailorkit.services.schema import DEFAULT_ORDER, SECTIONS, Resume, ShortenResult, TailorResult

MAX_SHORTEN_ATTEMPTS = 3


def load_prompt(name):
    with open(os.path.join(config.PROMPTS_DIR, f"{name}.md"), encoding="utf-8") as fh:
        return fh.read().strip()


def extract_resume(pdf_path):
    text, links = pdf_text.extract(pdf_path)
    user = f"RESUME TEXT:\n{text}\n\nHYPERLINKS IN THE PDF:\n" + ("\n".join(links) or "(none)")
    result = llm.complete_json(load_prompt("extract"), user, Resume, max_tokens=8000, temperature=0)
    return result.model_dump()


def _block(title, body):
    return f"=== {title} ===\n{body.strip() if isinstance(body, str) else json.dumps(body, indent=2)}\n"


def tailor(base, job_description, instructions, current=None):
    """Returns a TailorResult. With `current` (a previous tailored resume),
    the instructions are a revision of that draft rather than a fresh start."""
    parts = [_block("BASE RESUME", base), _block("JOB DESCRIPTION", job_description)]
    if current is not None:
        parts.append(_block("CURRENT TAILORED DRAFT", current))
        parts.append(_block(
            "CANDIDATE INSTRUCTIONS",
            "Revise the CURRENT TAILORED DRAFT as follows, keeping everything else about it the same. "
            "The BASE RESUME is still the source of truth for facts.\n\n" + (instructions or "(none)"),
        ))
    else:
        parts.append(_block("CANDIDATE INSTRUCTIONS", instructions or "(none)"))
    return llm.complete_json(load_prompt("resume_tailor"), "\n".join(parts), TailorResult, max_tokens=8000, temperature=0.3)


def shorten(resume, job_description, instructions, pages, overflow):
    parts = [
        _block("RESUME", resume),
        _block("JOB DESCRIPTION", job_description),
        _block("CANDIDATE INSTRUCTIONS", instructions or "(none)"),
        _block("OVERFLOW", f"Typeset length: {pages} pages. Text that spilled past page one:\n{overflow or '(unknown)'}"),
    ]
    return llm.complete_json(load_prompt("shorten"), "\n".join(parts), ShortenResult, max_tokens=8000, temperature=0.2)


def _norm(text):
    return " ".join((text or "").replace("**", "").lower().split())


def _same_company(a, b):
    """Loose match for a company name the model trimmed or expanded
    ("SculptSoft LLC." vs "SculptSoft")."""
    a, b = (re.sub(r"[^a-z0-9 ]", "", _norm(x)).split() for x in (a, b))
    return bool(a and b) and (a[0] == b[0] or set(a) <= set(b) or set(b) <= set(a))


def keep_section_order(base, resume):
    """Sections stay in the base resume's order. A summary the base didn't
    have (asked for in the instructions) goes first."""
    order = [s for s in base.get("section_order") or DEFAULT_ORDER if s in SECTIONS]
    for section in SECTIONS:
        if section not in order and resume.get(section):
            order.insert(0, section) if section == "summary" else order.append(section)
    return order


def with_email(resume, email):
    """The resume with `email` as its contact email (replacing any existing
    one, else added after the phone/first item). Empty email = unchanged."""
    if not email:
        return resume
    item = {"text": email, "url": f"mailto:{email}"}
    contact = [dict(c) for c in resume.get("contact") or []]
    spots = [i for i, c in enumerate(contact)
             if "@" in (c.get("text") or "") or (c.get("url") or "").lower().startswith("mailto:")]
    if spots:
        contact[spots[0]] = item
        contact = [c for i, c in enumerate(contact) if i not in spots[1:]]
    else:
        contact.insert(min(1, len(contact)), item)
    return {**resume, "contact": contact}


def with_projects(resume, names):
    """The resume with only the named projects, in the order named. None =
    the defaults (library.default_projects)."""
    from apps.tailorkit.services import library

    if names is None:
        names = library.default_projects(resume)
    by_name = {p["name"]: p for p in resume.get("projects") or []}
    return {**resume, "projects": [by_name[n] for n in dict.fromkeys(names) if n in by_name]}


def projects_note(base):
    """A line for the instructions so the chosen projects survive tailoring
    and the one-page trims."""
    names = [p["name"] for p in base.get("projects") or []]
    if not names:
        return "Leave out the projects section - the candidate chose no projects."
    return ("The candidate chose these projects for this resume; keep every one of them, "
            "in this order unless the instructions say otherwise: " + "; ".join(names) + ".")


def enforce_facts(base, resume):
    """Put back anything the model isn't allowed to change: the header,
    education, the section order, and each job's title/company/dates/
    location. A job is matched to the base by company + title, then company
    + dates, then company alone; one that matches nothing is dropped.
    Returns (resume, notes)."""
    notes = []
    resume = dict(resume)
    resume["name"] = base["name"]
    resume["contact"] = base.get("contact") or []
    resume["education"] = base.get("education") or []
    base_jobs = base.get("experience") or []
    kept, used = [], set()
    for job in resume.get("experience") or []:
        match = next(
            (i for i, b in enumerate(base_jobs) if i not in used
             and _norm(b["company"]) == _norm(job.get("company")) and _norm(b["title"]) == _norm(job.get("title"))),
            None,
        )
        if match is None:  # title reworded: fall back to company + dates
            match = next(
                (i for i, b in enumerate(base_jobs) if i not in used
                 and _norm(b["company"]) == _norm(job.get("company")) and _norm(b.get("dates")) == _norm(job.get("dates"))),
                None,
            )
        if match is None:  # title and dates both changed: the first unused job at that company
            match = next(
                (i for i, b in enumerate(base_jobs) if i not in used and _same_company(b["company"], job.get("company"))),
                None,
            )
        if match is None:
            notes.append(f"Removed \"{job.get('title')} at {job.get('company')}\" - it isn't in your base resume")
            continue
        used.add(match)
        b = base_jobs[match]
        if _norm(b["title"]) != _norm(job.get("title")):
            notes.append(f"Kept your real title \"{b['title']}\" (the model had changed it)")
        if _norm(b.get("dates")) != _norm(job.get("dates")):
            notes.append(f"Kept your real dates for {b['company']} ({b.get('dates')})")
        kept.append((match, {**job, **{k: b.get(k, "") for k in ("title", "company", "dates", "location")}}))
    # Jobs stay in the base resume's (reverse-chronological) order.
    resume["experience"] = [job for _, job in sorted(kept, key=lambda pair: pair[0])]
    order = keep_section_order(base, resume)
    asked = [x for x in resume.get("section_order") or [] if x in order]
    if asked != [x for x in order if x in asked]:
        notes.append("Kept your sections in their original order")
    resume["section_order"] = order
    return resume, notes


def fit_one_page(resume, out_dir, base, job_description, instructions, progress=lambda step: None):
    """Render; while it's over a page, ask the model to cut, then fall back to
    tighter spacing. Returns (resume, pages, level, notes)."""
    notes = []
    level = 0
    pdf = document.build(resume, out_dir, level)
    pages, overflow = document.page_info(pdf)
    attempt = 0
    while pages > 1 and attempt < MAX_SHORTEN_ATTEMPTS:
        attempt += 1
        progress(f"Over one page - trimming (pass {attempt})")
        result = shorten(resume, job_description, instructions, pages, overflow)
        resume, fact_notes = enforce_facts(base, result.resume.model_dump())
        notes += result.changes + fact_notes
        pdf = document.build(resume, out_dir, level)
        pages, overflow = document.page_info(pdf)
    while pages > 1 and level < len(document.LEVELS) - 1:
        level += 1
        pdf = document.build(resume, out_dir, level)
        pages, overflow = document.page_info(pdf)
        notes.append("Tightened line spacing" + (" and smaller type" if document.LEVELS[level]["body"] < document.LEVELS[0]["body"] else "") + " to fit one page")
    if pages > 1:
        notes.append(f"Still {pages} pages after every fitting step - try asking for fewer projects or bullets")
    return resume, pages, level, notes
