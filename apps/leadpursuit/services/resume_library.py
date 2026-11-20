"""Your own ready-made resumes, one per kind of role, attached exactly as-is.

Layout: instance/resume_library/<Role_Name>/<file>.pdf - the folder name is
the label shown in the dropdowns ("Software_Engineer" -> "Software Engineer").
A loose PDF directly in the library folder works too (its file name is the
label). Drafting picks one by name, or "auto" matches the job title.
"""
import os
import re
from dataclasses import dataclass

import config
from services import naming

AUTO = "auto"  # match the role title, else your default
TAILOR = "tailor"  # AI-tailor the structured profile to the posting
NONE = "none"  # send the email with no resume attached

# Words in a folder name that a job title might spell out instead.
ALIASES = {
    "ml": ("ml", "machine learning"),
    "ai": ("ai", "artificial intelligence", "llm", "genai", "gen ai"),
    "swe": ("swe", "software engineer"),
    "sde": ("sde", "software development engineer"),
}


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    path: str


def entries():
    """Every resume in the library, sorted by label."""
    root = config.RESUME_LIBRARY_DIR
    if not os.path.isdir(root):
        return []
    found = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if os.path.isdir(full):
            pdfs = sorted(f for f in os.listdir(full) if f.lower().endswith(".pdf") and not f.startswith("."))
            if pdfs:
                found.append(Entry(name, name.replace("_", " "), os.path.join(full, pdfs[0])))
        elif name.lower().endswith(".pdf") and not name.startswith("."):
            stem = name[:-4]
            found.append(Entry(stem, stem.replace("_", " "), full))
    return sorted(found, key=lambda e: e.label.lower())


def get(key):
    return next((e for e in entries() if e.key == key), None)


def default_entry():
    """The one marked default in Settings, else the first in the library."""
    from models import ResumeProfile

    library = entries()
    if not library:
        return None
    chosen = ResumeProfile.get_or_create().default_resume_key
    return next((e for e in library if e.key == chosen), library[0])


def default_path():
    """What "your default resume" means everywhere: the library default, or
    an older single uploaded default_resume.pdf if there's no library."""
    entry = default_entry()
    if entry:
        return entry.path
    return config.DEFAULT_RESUME_PATH if os.path.exists(config.DEFAULT_RESUME_PATH) else None


def _words(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()


def guess(title):
    """The library resume whose name best matches a job title, or None.
    Every word of the folder name has to appear; the longest name wins, so
    "Senior Data Engineer" picks Data_Engineer over a plain Engineer."""
    haystack = " " + " ".join(_words(title)) + " "
    best = None
    for entry in entries():
        words = _words(entry.label)
        if not words:
            continue
        if all(any(f" {alias} " in haystack for alias in ALIASES.get(w, (w,))) for w in words):
            if best is None or len(words) > len(_words(best.label)):
                best = entry
    return best


def pick(choice, title=None):
    """Resolve a dropdown value to a library entry. AUTO falls back to the
    default; an unknown name returns None."""
    if choice == AUTO:
        return guess(title) or default_entry()
    return get(choice)


def valid_choice(value, allow_auto=True):
    """A dropdown value safe to store, or None."""
    if value in (TAILOR, NONE) or (allow_auto and value == AUTO):
        return value
    return value if value and get(value) else None


def save_upload(label, upload, full_name=None):
    """Add or replace one library resume from Settings."""
    key = naming.safe_name(label)
    if not key:
        raise ValueError("Give the resume a name, like Software Engineer.")
    # "software engineer" replaces an existing Software_Engineer folder.
    key = next((e.key for e in entries() if e.key.lower() == key.lower() and os.path.isdir(os.path.dirname(e.path))), key)
    folder = os.path.join(config.RESUME_LIBRARY_DIR, key)
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if old.lower().endswith(".pdf"):
            os.remove(os.path.join(folder, old))
    upload.save(os.path.join(folder, naming.resume_filename(full_name) if full_name else "resume.pdf"))
    return key
