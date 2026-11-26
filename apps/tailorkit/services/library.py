"""Your one base resume: instance/base_resume/<file>.pdf (the Software
Engineer resume). Every tailored resume starts from it.

The model never sees the PDF itself. The first time it's used, its text
(with bold kept) is read into the structured shape and cached as base.json
beside the PDF; replacing the PDF invalidates the cache.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass

from apps.tailorkit import config

CACHE_NAME = "base.json"
LABEL = "Software Engineer"


@dataclass(frozen=True)
class Entry:
    path: str
    label: str = LABEL

    @property
    def folder(self):
        return os.path.dirname(self.path)

    @property
    def cache_path(self):
        return os.path.join(self.folder, CACHE_NAME)

    @property
    def is_read(self):
        return _load_cache(self) is not None


def current():
    """The base resume, or None if there's no PDF yet."""
    folder = config.BASE_RESUME_DIR
    pdfs = sorted(f for f in os.listdir(folder) if f.lower().endswith(".pdf") and not f.startswith(".")) if os.path.isdir(folder) else []
    return Entry(os.path.join(folder, pdfs[0])) if pdfs else None


def save_upload(upload):
    """Replace the base resume with an uploaded PDF."""
    folder = config.BASE_RESUME_DIR
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        path = os.path.join(folder, old)
        if os.path.isfile(path):
            os.remove(path)
    filename = os.path.basename(upload.filename or "resume.pdf")
    upload.save(os.path.join(folder, re.sub(r"[^A-Za-z0-9._-]+", "_", filename) or "resume.pdf"))


def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _load_cache(entry):
    try:
        with open(entry.cache_path) as fh:
            cached = json.load(fh)
    except (OSError, ValueError):
        return None
    return cached["resume"] if cached.get("source_sha") == _sha(entry.path) else None


def structured(entry, refresh=False):
    """The base resume as a schema.Resume dict, reading the PDF with the
    model on first use (or when refresh=True)."""
    from apps.tailorkit.services import tailor

    if not refresh:
        cached = _load_cache(entry)
        if cached is not None:
            return cached
    resume = tailor.extract_resume(entry.path)
    with open(entry.cache_path, "w") as fh:
        json.dump({"source_sha": _sha(entry.path), "resume": resume}, fh, indent=2)
    return resume


def project_names(entry):
    """The base resume's project names, or None if it hasn't been read yet
    (the form can't list them until then)."""
    cached = _load_cache(entry) if entry else None
    return None if cached is None else [p["name"] for p in cached.get("projects") or []]


def default_projects(resume):
    """Names of the projects ticked by default, in config.DEFAULT_PROJECTS
    order: each keyword picks the first project whose name or bullets
    contain it. If none match (the resume changed), all of them."""
    projects = resume.get("projects") or []
    picked = []
    for key in config.DEFAULT_PROJECTS:
        for p in projects:
            if p["name"] not in picked and key in " ".join([p["name"], *(p.get("bullets") or [])]).lower():
                picked.append(p["name"])
                break
    return picked or [p["name"] for p in projects]


def ordered_projects(names, chosen):
    """All project names for the form: the chosen ones first, in their
    order, then the rest in resume order."""
    chosen = [n for n in chosen if n in names]
    return chosen + [n for n in names if n not in chosen]
