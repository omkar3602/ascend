"""The Reachout tab (build plan red 3): a LinkedIn note or an email for one
person about one role, copy-ready. TailorKit never sends anything: you send it
yourself, then log it in LeadPursuit.

Each channel has its own prompt, prompts/reachout_linkedin.md and
prompts/reachout_email.md, with the rules for filling in one of its fixed
messages in prompts/templates/, a quick chat or a referral. All are re-read on every call; git keeps each version, and each draft records the commits it was
written with so reply rates per version come straight from LeadPursuit's
history. Without all the files the tab can't generate.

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
from core import settings

PROMPTS = {"linkedin": "reachout_linkedin", "email": "reachout_email"}   # channel: its file in prompts/
CHANNELS = [("linkedin", "LinkedIn note"), ("email", "Email")]
MESSAGES = [("quick_chat", "Quick chat"), ("referral", "Referral")]   # each channel has a template for each; the first is the default
LINKEDIN_NOTE_LIMIT = 300        # characters in a LinkedIn connection note (200 without Premium)


def prompt_path(channel):
    return os.path.join(config.PROMPTS_DIR, f"{PROMPTS[channel]}.md")


def template_path(channel, message):
    return os.path.join(config.PROMPTS_DIR, "templates", f"{channel}_{message}.md")


def has_prompt():
    """Both channels' prompts and all their templates are there."""
    return all(os.path.exists(prompt_path(channel)) and all(os.path.exists(template_path(channel, key)) for key, _ in MESSAGES)
               for channel in PROMPTS)


def version(path):
    """The file's last commit (short hash), with "+edits" if it has changed since."""
    cwd = os.path.dirname(path)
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
    """The base resume as the model sees it: only what's really on it (contact is for a template with a blank for it)."""
    keep = {k: base.get(k) for k in ("name", "contact", "summary", "education", "skills", "experience", "projects")}
    return json.dumps(keep, indent=1)


def made_with(draft):
    """What wrote a draft, e.g. "reachout_linkedin.md @ a1b2c3d, linkedin_referral.md @ d4e5f6a"."""
    text = f"{draft.get('prompt_file') or 'reachout.md'} @ {draft['prompt_version']}"   # reachout.md: before #75
    if draft.get("template_file"):
        text += f", {draft['template_file']} @ {draft['template_version']}"
    return text


def _fill_settings(template):
    """Fill the blanks that come from Settings, so personal details aren't in the prompts (#75).
    With no name set, {my_name} is left for the model to take from the base resume."""
    name = settings.get_text("tailorkit.my_name")
    if name:
        template = template.replace("{my_name}", name)
    return template.replace("{booking_link}", settings.get_text("tailorkit.booking_link") or "[MISSING: booking_link]")


def generate(job_description, recipient, channel, base=None, message=MESSAGES[0][0], instructions=""):
    """One draft. recipient: {name, title, company}; message: which template;
    instructions: your own words for this one message (#138). Returns a dict ready to save."""
    if not os.path.exists(prompt_path(channel)):
        raise RuntimeError(f"There's no Reachout prompt yet (prompts/{PROMPTS[channel]}.md).")
    base = base or library.structured(library.current())
    with open(prompt_path(channel), encoding="utf-8") as fh:
        system = fh.read()
    limit = (f"A LinkedIn connection note: at most {LINKEDIN_NOTE_LIMIT} characters, no subject."
             if channel == "linkedin" else "An email: a subject line and a body of at most 120 words.")
    template = template_path(channel, message)
    with open(template, encoding="utf-8") as fh:
        template_text = _fill_settings(fh.read().strip())
    user = (f"RECIPIENT: {recipient.get('name') or 'unknown'}, {recipient.get('title') or 'title unknown'}, "
            f"at {recipient.get('company') or 'the company'}\n"
            f"CHANNEL: {dict(CHANNELS)[channel]}. {limit}\n"
            f"TEMPLATE:\n{template_text}\n\n"
            f"JOB DESCRIPTION:\n{job_description}\n\n"
            f"BASE RESUME (the only facts about the candidate's background you may use):\n{_facts(base)}\n\n"
            f"CANDIDATE INSTRUCTIONS:\n{instructions or '(none)'}")
    result = llm.complete_json(system, user, ReachoutDraft, max_tokens=6000)   # the deployment reasons before it writes
    body = result.body.strip()
    return {
        "subject": result.subject.strip() if channel == "email" else "",
        "body": body,
        "word_count": len(body.split()),
        "characters": len(body),
        "facts_used": [f for f in result.facts_used if f.strip()],
        "prompt_file": f"{PROMPTS[channel]}.md",
        "prompt_version": version(prompt_path(channel)),
        "message": message,
        "instructions": instructions,
        "template_file": os.path.basename(template),
        "template_version": version(template),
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
