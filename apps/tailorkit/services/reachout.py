"""The Reachout tab (build plan red 3): a LinkedIn note or an email for one
person about one role, copy-ready. TailorKit never sends anything: you send it
yourself, then log it in LeadPursuit.

The prompt is prompts/reachout.md, re-read on every call; git keeps each
version, and each draft records the prompt's commit so reply rates per
version come straight from LeadPursuit's history. Until that file exists (it
starts from Omkar's Instagram prompt, read line by line first) the tab can't
generate.

Facts come only from the base resume, never from a tailored one: a tailored
resume may phrase work to fit a posting, and a recruiter shouldn't read a
claim twice.

Drafts are saved next to the resume runs in instance/outputs/: inside the
run's folder when the job came from a run (the job's resume and messages stay
together), or in their own reachout-<id>/ folder for a pasted description.
"""
import glob
import json
import os
import re
import secrets
import subprocess
from datetime import datetime

from apps.tailorkit import config
from apps.tailorkit.services import library, llm
from apps.tailorkit.services.schema import ReachoutDraft

PROMPT = "reachout"
CHANNELS = [("linkedin", "LinkedIn note"), ("email", "Email")]
TONES = [("direct", "Simple and direct"), ("warm", "Warm"), ("formal", "Formal")]
LINKEDIN_NOTE_LIMIT = 300        # characters in a LinkedIn connection note (200 without Premium)


def prompt_path():
    return os.path.join(config.PROMPTS_DIR, f"{PROMPT}.md")


def has_prompt():
    return os.path.exists(prompt_path())


def prompt_version():
    """The prompt's last commit (short hash), with "+edits" if the file has changed since."""
    path, cwd = prompt_path(), os.path.dirname(prompt_path())
    try:
        commit = subprocess.run(["git", "log", "-1", "--format=%h", "--", path], cwd=cwd,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", path], cwd=cwd,
                               capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if not commit:
        return "not committed"
    return f"{commit}+edits" if dirty else commit


def _facts(base):
    """The base resume as the model sees it: only what's really on it (contact is for an email's sign-off)."""
    keep = {k: base.get(k) for k in ("name", "contact", "summary", "education", "skills", "experience", "projects")}
    return json.dumps(keep, indent=1)


def generate(job_description, recipient, channel, tone, base=None):
    """One draft. recipient: {name, title, company}. Returns a dict ready to save."""
    if not has_prompt():
        raise RuntimeError("There's no Reachout prompt yet (prompts/reachout.md).")
    base = base or library.structured(library.current())
    with open(prompt_path(), encoding="utf-8") as fh:
        system = fh.read()
    limit = (f"A LinkedIn connection note: at most {LINKEDIN_NOTE_LIMIT} characters, no subject."
             if channel == "linkedin" else "An email: a short subject line and a body of at most 120 words.")
    user = (f"RECIPIENT: {recipient.get('name') or 'unknown'}, {recipient.get('title') or 'title unknown'}, "
            f"at {recipient.get('company') or 'the company'}\n"
            f"CHANNEL: {dict(CHANNELS)[channel]}. {limit}\n"
            f"TONE: {dict(TONES)[tone]}\n\n"
            f"JOB DESCRIPTION:\n{job_description}\n\n"
            f"BASE RESUME (the only facts you may use about the candidate):\n{_facts(base)}")
    result = llm.complete_json(system, user, ReachoutDraft, max_tokens=6000)   # the deployment reasons before it writes
    body = result.body.strip()
    return {
        "subject": result.subject.strip() if channel == "email" else "",
        "body": body,
        "word_count": len(body.split()),
        "characters": len(body),
        "facts_used": [f for f in result.facts_used if f.strip()],
        "prompt_version": prompt_version(),
    }


# --- drafts on disk -----------------------------------------------------------

def _valid(draft_id):
    return bool(re.fullmatch(r"r\d{8}-\d{6}-[0-9a-f]{4}", draft_id or ""))


def save(draft, run_id=None):
    """Store a draft beside its resume run (or in its own folder); returns its id."""
    draft_id = datetime.now().strftime("r%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    folder = os.path.join(config.OUTPUTS_DIR, run_id) if run_id else os.path.join(config.OUTPUTS_DIR, f"reachout-{draft_id}")
    os.makedirs(folder, exist_ok=True)
    draft = {**draft, "id": draft_id, "run_id": run_id, "created_at": datetime.now().isoformat(timespec="seconds")}
    with open(os.path.join(folder, f"reachout-{draft_id}.json"), "w") as fh:
        json.dump(draft, fh, indent=2)
    return draft_id


def load(draft_id):
    if not _valid(draft_id):
        return None
    for path in glob.glob(os.path.join(config.OUTPUTS_DIR, "*", f"reachout-{draft_id}.json")):
        with open(path) as fh:
            return json.load(fh)
    return None


def update(draft_id, **fields):
    for path in glob.glob(os.path.join(config.OUTPUTS_DIR, "*", f"reachout-{draft_id}.json")) if _valid(draft_id) else []:
        with open(path) as fh:
            draft = json.load(fh)
        draft.update(fields)
        with open(path, "w") as fh:
            json.dump(draft, fh, indent=2)
        return draft
    return None
