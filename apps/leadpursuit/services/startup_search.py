"""Finds hiring startups. The only source so far is Y Combinator, read from
the free community mirror of YC's directory (yc-oss.github.io), which lists
every YC company YC marks as hiring. No key needed.

The list is ~2.5 MB, so it's cached on disk and refreshed at most every
CACHE_HOURS. A failed refresh falls back to the stale copy.
"""
import json
import os
import re
import time
from urllib.parse import urlparse

import requests

from apps.leadpursuit import config

YC_HIRING_URL = "https://yc-oss.github.io/api/companies/hiring.json"
CACHE_PATH = os.path.join(config.INSTANCE_DIR, "yc_hiring.json")
CACHE_HOURS = 12
US_REGIONS = {"United States of America", "America / Canada"}
REMOTE_REGIONS = {"Remote", "Fully Remote", "Partly Remote"}


def _load():
    fresh = os.path.exists(CACHE_PATH) and time.time() - os.path.getmtime(CACHE_PATH) < CACHE_HOURS * 3600
    if not fresh:
        try:
            resp = requests.get(YC_HIRING_URL, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            with open(CACHE_PATH, "w") as fh:
                json.dump(data, fh)
            return data
        except (requests.RequestException, ValueError, OSError):
            if not os.path.exists(CACHE_PATH):
                raise
    with open(CACHE_PATH) as fh:
        return json.load(fh)


def batch_year(batch):
    match = re.search(r"(\d{4})", batch or "")
    return int(match.group(1)) if match else None


def domain_of(website):
    host = (urlparse(website or "").netloc or "").lower()
    return host[4:] if host.startswith("www.") else host or None


def _normalize(raw):
    return {
        "slug": raw.get("slug"),
        "name": raw.get("name") or "",
        "one_liner": raw.get("one_liner") or "",
        "website": raw.get("website") or "",
        "domain": domain_of(raw.get("website")),
        "location": raw.get("all_locations") or "",
        "team_size": raw.get("team_size"),
        "batch": raw.get("batch") or "",
        "year": batch_year(raw.get("batch")),
        "stage": raw.get("stage") or "",
        "industry": raw.get("industry") or "",
        "tags": raw.get("tags") or [],
        "regions": set(raw.get("regions") or []),
        "yc_url": raw.get("url") or "",
        "jobs_url": f"https://www.ycombinator.com/companies/{raw.get('slug')}/jobs",
    }


def search(q="", where="us", max_team=None, since_year=None, limit=100, companies=None):
    """Filters the YC hiring list. `companies` lets tests pass rows directly.
    Returns (rows, total_matched), newest batch first."""
    rows = [_normalize(c) for c in (companies if companies is not None else _load())]
    q = q.strip().lower()
    out = []
    for row in rows:
        if where == "us" and not row["regions"] & US_REGIONS:
            continue
        if where == "remote" and not row["regions"] & REMOTE_REGIONS:
            continue
        if where == "us_or_remote" and not row["regions"] & (US_REGIONS | REMOTE_REGIONS):
            continue
        if max_team and (row["team_size"] or 0) > max_team:
            continue
        if since_year and (row["year"] or 0) < since_year:
            continue
        if q:
            haystack = " ".join([row["name"], row["one_liner"], row["industry"], " ".join(row["tags"])]).lower()
            if not all(word in haystack for word in q.split()):
                continue
        out.append(row)
    out.sort(key=lambda r: (-(r["year"] or 0), r["name"].lower()))
    return out[:limit], len(out)


def find(slug, companies=None):
    for raw in companies if companies is not None else _load():
        if raw.get("slug") == slug:
            return _normalize(raw)
    return None
