"""Your base resumes: instance/resume_library/<Role_Name>/<file>.pdf, the
same layout as email-sender's library (the folder name is the label).

The model never sees the PDF itself. The first time a resume is used, its
text (with bold kept) is read into the structured shape and cached as
base.json beside the PDF; replacing the PDF invalidates the cache.
"""
import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass

import config

CACHE_NAME = "base.json"


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    path: str

    @property
    def folder(self):
        return os.path.dirname(self.path)

    @property
    def cache_path(self):
        return os.path.join(self.folder, CACHE_NAME)

    @property
    def is_read(self):
        cached = _load_cache(self)
        return cached is not None


def entries():
    root = config.RESUME_LIBRARY_DIR
    found = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, name)
        if not os.path.isdir(folder):
            continue
        pdfs = sorted(f for f in os.listdir(folder) if f.lower().endswith(".pdf") and not f.startswith("."))
        if pdfs:
            found.append(Entry(name, name.replace("_", " "), os.path.join(folder, pdfs[0])))
    return sorted(found, key=lambda e: e.label.lower())


def get(key):
    return next((e for e in entries() if e.key == key), None)


def safe_key(label):
    return re.sub(r"[^A-Za-z0-9]+", "_", (label or "").strip()).strip("_")[:60]


def save_upload(label, upload):
    """Add or replace one base resume. Returns its key."""
    key = safe_key(label)
    if not key:
        raise ValueError("Give the resume a name, like Software Engineer.")
    key = next((e.key for e in entries() if e.key.lower() == key.lower()), key)
    folder = os.path.join(config.RESUME_LIBRARY_DIR, key)
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        os.remove(os.path.join(folder, old))
    filename = os.path.basename(upload.filename or "resume.pdf")
    upload.save(os.path.join(folder, re.sub(r"[^A-Za-z0-9._-]+", "_", filename) or "resume.pdf"))
    return key


def delete(key):
    entry = get(key)
    if entry:
        shutil.rmtree(entry.folder)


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
    from services import tailor

    if not refresh:
        cached = _load_cache(entry)
        if cached is not None:
            return cached
    resume = tailor.extract_resume(entry.path)
    with open(entry.cache_path, "w") as fh:
        json.dump({"source_sha": _sha(entry.path), "resume": resume}, fh, indent=2)
    return resume
