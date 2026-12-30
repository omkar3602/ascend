"""Which resume each application goes out with (#177).

Tsenta keeps several resume profiles; apply-to-job takes a `resumeProfileId`. Three variants are
routed here: Data Engineer, Software Engineer and ML/AI. The job's title decides first, then Tsenta's
`roleFamily`; a job neither settles goes with the default profile.

Each variant's Tsenta profile id is a line in Settings. Empty means that variant uses the
default profile too, so routing changes nothing until the ids are filled in.
"""
from __future__ import annotations

import re

from core import settings

DATA, BACKEND, ML = "data", "backend", "ml"
LABELS = {DATA: "Data Engineer", BACKEND: "Software Engineer", ML: "ML/AI"}
SETTING = {DATA: "autoapply.profile_data", BACKEND: "autoapply.profile_backend", ML: "autoapply.profile_ml"}


def _words(*patterns):
    return re.compile(r"\b(?:" + "|".join(patterns) + r")\b", re.I)


# Checked in this order: "Machine Learning Data Engineer" is ML/AI, "Software Engineer, Data" is data.
TITLE_RULES = [
    (ML, _words(r"machine[ -]learning", r"ml", r"mlops", r"ai", r"a\.i\.", r"artificial intelligence", r"llms?",
                r"gen ?ai", r"generative", r"deep learning", r"nlp", r"computer vision", r"data scien\w*",
                r"applied scien\w*", r"research scien\w*", r"research engineer")),
    (DATA, _words(r"data", r"analytics", r"etl", r"elt", r"bi", r"business intelligence", r"warehous\w*",
                  r"big data")),
    (BACKEND, _words(r"software", r"backend", r"back[ -]end", r"full[ -]?stack", r"platform", r"sde",
                     r"swe", r"developer", r"api", r"server", r"infrastructure", r"distributed systems",
                     r"java", r"python", r"golang", r"node(?:\.?js)?", r"web")),
]
# Tsenta's roleFamily, when the title doesn't say. Tsenta files data engineering under DATA_SCIENCE.
FAMILY = {"DATA_SCIENCE": DATA, "SOFTWARE_ENGINEERING": BACKEND, "IT_OPERATIONS": BACKEND}


def variant(title, role_family=None):
    """DATA, BACKEND, ML, or None for the default profile."""
    for key, pattern in TITLE_RULES:
        if pattern.search(title or ""):
            return key
    return FAMILY.get((role_family or "").upper())


def profile_id(key):
    """The Tsenta profile id set for a variant, or None (the default profile)."""
    if key is None:
        return None
    return (settings.get_text(SETTING[key]) or "").strip() or None


def label(key):
    """What Auto History shows: the variant, or Default."""
    return LABELS.get(key, "Default")
