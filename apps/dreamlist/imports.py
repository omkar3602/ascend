"""DreamList's two spreadsheet imports (build plan red 1), .xlsx by default
(the first sheet only, like LeadPursuit's Import a list) or .csv:

  target companies   columns company, careers_url, notes. Re-uploading updates
                     the companies instead of duplicating them.
  openings           columns company, role, location, link, date posted: one
                     row per opening at a target company, from Claude Duet or
                     you. Each new one becomes a card under To apply.

Openings only ever go to DreamList, and only for companies on the target list.
AutoApply's title, US-location and experience rules (which AutoApply offers
as "role_skip_reason") keep the board to roles you'd actually apply to.
Importing the same file twice adds nothing.
"""
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from openpyxl import load_workbook

from apps.dreamlist import board
from core import companies
from core.db import db
from core.models import Company, JobPosting
from core.web import ask

# Header spellings each column answers to (lowercase, punctuation and spaces dropped).
TARGET_COLUMNS = {"company": ("company", "companyname", "name"), "careers_url": ("careersurl", "careers", "careerspage", "url", "link"),
                  "notes": ("notes", "note")}
OPENING_COLUMNS = {"company": ("company", "companyname"), "role": ("role", "title", "jobtitle", "position"),
                   "location": ("location", "locations"), "link": ("link", "url", "joblink", "applylink", "posting"),
                   "posted": ("dateposted", "posted", "postedon", "date")}


class SheetError(ValueError):
    pass


def _key(header):
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def read_rows(filename, data):
    """[{header: value}] from the first sheet of an .xlsx, or a .csv."""
    name = (filename or "").lower()
    if name.endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
    elif name.endswith((".xlsx", ".xlsm")):
        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as exc:  # noqa: BLE001 - shown to you
            raise SheetError(f"Couldn't read that workbook: {exc}") from exc
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    else:
        raise SheetError("Upload an .xlsx (or .csv) file.")
    rows = [r for r in rows if any(v not in (None, "") for v in r)]
    if not rows:
        raise SheetError("That sheet is empty.")
    return rows[0], rows[1:]


def _pick(header, columns, required):
    found = {}
    keys = [_key(h) for h in header]
    for name, spellings in columns.items():
        index = next((i for i, k in enumerate(keys) if k in spellings), None)
        if index is not None:
            found[name] = index
    missing = [name for name in required if name not in found]
    if missing:
        raise SheetError(f"The first row needs a column for: {', '.join(missing)}.")
    return found


def _cell(row, index):
    if index is None or index >= len(row) or row[index] is None:
        return ""
    value = row[index]
    if isinstance(value, (datetime, date)):
        return value
    return " ".join(str(value).split())


@dataclass
class Report:
    added: list = field(default_factory=list)      # names or "role at company"
    updated: list = field(default_factory=list)
    already: list = field(default_factory=list)
    skipped: list = field(default_factory=list)    # (row label, why)


def import_targets(filename, data):
    """Add or update target companies; returns a Report. The caller commits."""
    header, rows = read_rows(filename, data)
    cols = _pick(header, TARGET_COLUMNS, required=("company",))
    report = Report()
    now = datetime.utcnow()
    for row in rows:
        name = _cell(row, cols.get("company"))
        if not name or not companies.normalize_company_name(name):
            continue
        careers = _cell(row, cols.get("careers_url"))
        if careers and not str(careers).lower().startswith(("http://", "https://")):
            careers = f"https://{careers}"
        notes = _cell(row, cols.get("notes"))
        company = companies.get_or_create(name)
        was_target = company.is_target
        changed = bool(careers and careers != company.careers_url) or bool(notes and notes != company.target_notes)
        company.is_target = True
        company.target_since = company.target_since or now
        if careers:
            company.careers_url = careers
        if notes:
            company.target_notes = notes
        (report.updated if was_target and changed else report.already if was_target else report.added).append(company.name)
    return report


def add_target(name, careers_url="", notes=""):
    company = companies.get_or_create(name)
    company.is_target = True
    company.target_since = company.target_since or datetime.utcnow()
    company.careers_url = careers_url or company.careers_url
    company.target_notes = notes or company.target_notes
    return company


def targets():
    return Company.query.filter(Company.is_target).order_by(Company.name).all()


def _posted(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def import_openings(filename, data):
    """A day's openings at your target companies -> cards under To apply. Returns a Report; the caller commits."""
    header, rows = read_rows(filename, data)
    cols = _pick(header, OPENING_COLUMNS, required=("company", "role"))
    report = Report()
    target_keys = {c.normalized_name for c in targets()}
    for row in rows:
        company, role = _cell(row, cols.get("company")), _cell(row, cols.get("role"))
        if not company or not role:
            continue
        label = f"{role} at {company}"
        if companies.normalize_company_name(company) not in target_keys:
            report.skipped.append((label, "not on your target list"))
            continue
        location, link = _cell(row, cols.get("location")), _cell(row, cols.get("link"))
        if link and not str(link).lower().startswith(("http://", "https://")):
            link = ""
        reason = ask("role_skip_reason", role, location, default=None)
        if reason:
            report.skipped.append((label, reason))
            continue
        if not link and JobPosting.query.filter(JobPosting.source == board.SOURCE, JobPosting.url.is_(None),
                                                db.func.lower(JobPosting.title) == role.lower(),
                                                JobPosting.company_id == companies.find(company).id).first():
            report.already.append(label)
            continue
        card, created = board.add_opening(company, role, link, location, posted_at=_posted(_cell(row, cols.get("posted"))))
        (report.added if created else report.already).append(label)
    return report
