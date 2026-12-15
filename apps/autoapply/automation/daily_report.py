"""The daily report (#165): one New York day of hourly runs, as a PDF.

    build(day) -> the day's numbers      render(data) -> HTML      to_pdf(html) -> PDF bytes
    save(day)  -> writes daily_reports/<day>.pdf and <day>.json in AutoApply's instance folder

Every hourly run looks at the same open jobs again, so a job counts once a day, by its final
outcome: an application (or an attempt) wins over any skip, otherwise the day's last reason counts,
"too old" only when there was no other (a job skipped at 9 AM for a rejection is "too old" by noon). A company counts as skipped when none of its jobs was applied to that day.

The decisions are kept 14 days (auto_apply_run.DECISION_KEEP_DAYS), so the worker saves each day's
report at 9:45 PM New York time (report_tick), ready by 10 PM, and the saved PDFs are the history. It
covers the runs up to then: the 10 PM and 11 PM runs are in Hourly runs, not in a report. The PDF is printed
by the Chrome that Playwright already drives, so there is no new dependency.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone

from flask import current_app, render_template

from apps.autoapply import config as cfg
from apps.autoapply.automation import filters
from apps.autoapply.automation.auto_apply_run import DAY_TZ, DECISION_KEEP_DAYS
from apps.autoapply.models import AutoApplyDecision, AutoApplyRun

log = logging.getLogger(__name__)

REPORT_DIR = os.path.join(cfg.INSTANCE_DIR, "daily_reports")
SETTING = "autoapply.daily_report"
CHECK_INTERVAL_S = 600
REPORT_AT = dtime(21, 45)               # New York time: saved by the next check, ready by 10 PM. The 10 and 11 PM runs come after it.
LIST_ALL_UP_TO = 80                     # a reason with more companies than this lists the top LIST_TOP
LIST_TOP = 50

# Outcome -> (label, colour). The order is the legend's tie-break order.
APPLIED = ("applied", "pending", "needs_you")
OUTCOMES = {
    "applied": ("Applied", "#1F9D55"),
    "would_apply": ("Would apply (dry run)", "#1F9D55"),
    "already_applied": ("Already applied (Tsenta says)", "#7FC8A0"),
    "failed": ("Apply failed", "#C53030"),
    "capped": ("Over the run or daily limit", "#2F6FED"),
    "title": ("Not a target role", "#A0AEC0"),
    "recency": ("Too old, or posting time unknown", "#CBD5E0"),
    "location": ("Outside the US", "#805AD5"),
    "experience": ("Too senior (over 5 years)", "#DD6B20"),
    "sponsorship": ("No sponsorship", "#E53E3E"),
    "clearance": ("Clearance or citizenship", "#9B2C2C"),
    "recent-rejection": ("Rejected in the last 14 days", "#B4480E"),
    "company-limit": ("Already applied there today", "#38B2AC"),
    "no-apply-list": ("On your never-apply list", "#14213D"),
    "target-company": ("DreamList target (you apply)", "#D69E2E"),
    "blocked-domain": ("Site Tsenta can't submit on", "#718096"),
    "unsupported-ats": ("Application system Tsenta can't use", "#4A5568"),
    "duplicate": ("Already applied or seen", "#81E6D9"),
}
OTHER_COLOUR = "#E2E8F0"
# An attempt beats a skip; between attempts, the furthest one counts.
_ATTEMPT_RANK = {"applied": 0, "pending": 1, "needs_you": 2, "already_applied": 3, "would_apply": 4, "failed": 5, "rejected": 6}
STATUS_TEXT = {"applied": "Sent", "pending": "Sent, Tsenta finishing", "needs_you": "Waiting on you",
               "would_apply": "Would apply (dry run)"}
_REJECTION = re.compile(r"rejection on (\w+ \d+) - skipped until (\w+ \d+)")


# ---------------------------------------------------------------- the day's numbers

def day_bounds(day):
    """A New York day as naive UTC [start, end)."""
    start = datetime(day.year, day.month, day.day, tzinfo=DAY_TZ)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=DAY_TZ)
    as_utc = lambda dt: dt.astimezone(timezone.utc).replace(tzinfo=None)  # noqa: E731
    return as_utc(start), as_utc(end)


def ny_today(now_utc=None):
    return (now_utc or datetime.utcnow()).replace(tzinfo=timezone.utc).astimezone(DAY_TZ).date()


def _job_key(d):
    url = filters.normalize_url(d.url)
    return url or f"{filters.company_key(d.company)}|{(d.title or '').strip().lower()}"


def _outcome(decisions):
    """A job's decisions that day (oldest first) -> the one that sums it up. An attempt wins; otherwise the
    last reason other than "too old", since every job a run once judged on its merits ages out by evening."""
    attempts = [d for d in decisions if d.action in _ATTEMPT_RANK]
    if attempts:
        return min(attempts, key=lambda d: (_ATTEMPT_RANK[d.action], -d.id))
    judged = [d for d in decisions if d.category != "recency"]
    return (judged or decisions)[-1]


def _slice_key(d):
    if d.action in APPLIED:
        return "applied"
    if d.action in ("failed", "rejected"):
        return "failed"
    if d.action in ("would_apply", "already_applied", "capped"):
        return d.action
    return d.category or "other"


def build(day):
    """Everything the report shows for one New York day (a date)."""
    start, end = day_bounds(day)
    runs = AutoApplyRun.query.filter(AutoApplyRun.started_at >= start, AutoApplyRun.started_at < end).all()
    real = [r for r in runs if not r.dry_run]
    used = real or runs                                  # a day with only dry runs is reported as one
    decisions = (
        AutoApplyDecision.query.filter(AutoApplyDecision.run_id.in_([r.id for r in used]))
        .order_by(AutoApplyDecision.id).all()
    ) if used else []
    by_job = defaultdict(list)
    for d in decisions:
        by_job[_job_key(d)].append(d)
    final = [_outcome(ds) for ds in by_job.values()]

    names = defaultdict(Counter)                          # company key -> the spellings seen
    for d in final:
        names[filters.company_key(d.company) or "?"][(d.company or "Unknown company").strip()] += 1
    display = {key: spellings.most_common(1)[0][0] for key, spellings in names.items()}
    company = lambda d: filters.company_key(d.company) or "?"  # noqa: E731

    groups = defaultdict(list)
    for d in final:
        groups[_slice_key(d)].append(d)
    applied_keys = {company(d) for d in groups.get("applied", []) + groups.get("would_apply", [])}

    slices = []
    for key, rows in groups.items():
        label, colour = OUTCOMES.get(key, (key.replace("-", " ").capitalize(), OTHER_COLOUR))
        per_company = Counter(company(d) for d in rows)
        listed = sorted(per_company.items(), key=lambda kv: (-kv[1], display[kv[0]].lower()))
        shown = listed if len(listed) <= LIST_ALL_UP_TO else listed[:LIST_TOP]
        slices.append({
            "key": key, "label": label, "colour": colour, "jobs": len(rows), "companies": len(per_company),
            "listed": [(display[k], n) for k, n in shown], "more": len(listed) - len(shown),
        })
    order = list(OUTCOMES)
    slices.sort(key=lambda s: (s["key"] not in ("applied", "would_apply"), -s["jobs"],
                               order.index(s["key"]) if s["key"] in order else len(order)))
    total = sum(s["jobs"] for s in slices) or 1
    for s in slices:
        s["share"] = s["jobs"] / total

    applied = sorted(
        ({"company": display[company(d)], "title": d.title or "", "source": d.source or "", "url": d.url or "",
          "status": STATUS_TEXT.get(d.action, d.action), "at": d.created_at}
         for d in groups.get("applied", []) + groups.get("would_apply", [])),
        key=lambda row: row["at"] or start,
    )
    rejections = []
    for d in groups.get("recent-rejection", []):
        m = _REJECTION.search(d.reason or "")
        rejections.append({"company": display[company(d)], "title": d.title or "", "source": d.source or "",
                           "url": d.url or "", "rejected_on": m.group(1) if m else "", "until": m.group(2) if m else "",
                           "reason": d.reason or ""})
    rejections.sort(key=lambda row: (row["company"].lower(), row["title"].lower()))

    return {
        "day": day.isoformat(),
        "day_text": f"{day:%A, %B} {day.day}, {day.year}",
        "dry_run": not real and bool(runs),
        "runs": len(used),
        "jobs": len(final),
        "companies": len(display),
        "applied_jobs": len(applied),
        "applied_companies": len(applied_keys),
        "skipped_companies": len(set(display) - applied_keys),
        "slices": slices,
        "applied": applied,
        "rejections": rejections,
        "rejected_companies": len({filters.company_key(r["company"]) for r in rejections}),
        "generated_at": datetime.utcnow(),
    }


# ---------------------------------------------------------------- the pie chart

def pie_paths(slices, cx=110, cy=110, r=100):
    """SVG path data for each slice, clockwise from 12 o'clock: [(colour, d)]. One slice is a full circle."""
    shown = [s for s in slices if s["jobs"]]
    if len(shown) == 1:
        return [(shown[0]["colour"], f"M {cx - r} {cy} a {r} {r} 0 1 0 {2 * r} 0 a {r} {r} 0 1 0 {-2 * r} 0 Z")]
    paths, angle = [], -math.pi / 2
    for s in shown:
        sweep = 2 * math.pi * s["share"]
        x1, y1 = cx + r * math.cos(angle), cy + r * math.sin(angle)
        angle += sweep
        x2, y2 = cx + r * math.cos(angle), cy + r * math.sin(angle)
        large = 1 if sweep > math.pi else 0
        paths.append((s["colour"], f"M {cx} {cy} L {x1:.2f} {y1:.2f} A {r} {r} 0 {large} 1 {x2:.2f} {y2:.2f} Z"))
    return paths


# ---------------------------------------------------------------- HTML and PDF

def render(data):
    """The report's HTML. The worker has no request, and the suite's context processors want one."""
    with current_app.test_request_context("/autoapply/history/auto/reports"):
        return render_template("autoapply/daily_report_pdf.html", r=data, pie=pie_paths(data["slices"]))


def to_pdf(html):
    """Print the HTML with headless Chrome (the browser Playwright already uses here)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chrome")
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            return page.pdf(
                format="Letter", print_background=True, display_header_footer=True,
                margin={"top": "0.5in", "bottom": "0.6in", "left": "0.5in", "right": "0.5in"},
                header_template="<span></span>",
                footer_template='<div style="font-size:8px;color:#718096;width:100%;text-align:center">'
                                '<span class="pageNumber"></span> / <span class="totalPages"></span></div>',
            )
        finally:
            browser.close()


def pdf_for(day):
    """The PDF bytes for a day, made now (nothing saved)."""
    return to_pdf(render(build(day)))


# ---------------------------------------------------------------- saved reports

def _path(day, ext):
    return os.path.join(REPORT_DIR, f"{day.isoformat()}.{ext}")


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)                                 # never a half-written report


def save(day):
    """Make the day's report and keep it. Returns its summary."""
    data = build(day)
    pdf = to_pdf(render(data))
    os.makedirs(REPORT_DIR, exist_ok=True)
    summary = {k: data[k] for k in ("day", "dry_run", "runs", "jobs", "companies", "applied_jobs",
                                    "applied_companies", "skipped_companies", "rejected_companies")}
    summary["generated_at"] = data["generated_at"].isoformat(timespec="seconds")
    _write(_path(day, "pdf"), pdf)
    _write(_path(day, "json"), json.dumps(summary).encode())
    log.info("[daily report] saved %s: %s jobs, %s applied", day, data["jobs"], data["applied_jobs"])
    return summary


def saved_pdf(day):
    path = _path(day, "pdf")
    return path if os.path.exists(path) else None


def saved():
    """Every saved report's summary, newest first."""
    if not os.path.isdir(REPORT_DIR):
        return []
    rows = []
    for name in os.listdir(REPORT_DIR):
        if not name.endswith(".pdf"):
            continue
        try:
            day = date.fromisoformat(name[:-4])
        except ValueError:
            continue
        try:
            with open(_path(day, "json")) as fh:
                summary = json.load(fh)
        except (OSError, ValueError):
            summary = {"day": day.isoformat()}
        summary["date"] = day
        rows.append(summary)
    return sorted(rows, key=lambda row: row["date"], reverse=True)


def due_at(day):
    """When a day's report is made: REPORT_AT that evening, New York time, as naive UTC."""
    return datetime.combine(day, REPORT_AT, tzinfo=DAY_TZ).astimezone(timezone.utc).replace(tzinfo=None)


def days_without_report(now_utc=None):
    """Days (oldest first) past their REPORT_AT that had runs, whose decisions are all still kept, with no saved report."""
    now_utc = now_utc or datetime.utcnow()
    today = ny_today(now_utc)
    oldest = today - timedelta(days=DECISION_KEEP_DAYS - 1)
    start, _ = day_bounds(oldest)
    _, end = day_bounds(today)
    started = [row[0] for row in AutoApplyRun.query.with_entities(AutoApplyRun.started_at)
               .filter(AutoApplyRun.started_at >= start, AutoApplyRun.started_at < end)]
    days = sorted({ny_today(at) for at in started})
    return [d for d in days if not saved_pdf(d) and now_utc >= due_at(d)]


_last_check = None


def report_tick(app, now=None):
    """In the worker's schedule loop: saves any finished day's missing report, at most every CHECK_INTERVAL_S.
    Returns the days saved."""
    global _last_check
    from core import settings

    mono = time.monotonic() if now is None else now
    if _last_check is not None and mono - _last_check < CHECK_INTERVAL_S:
        return []
    _last_check = mono
    if not settings.get(SETTING):
        return []
    done = []
    for day in days_without_report():
        try:
            save(day)
            done.append(day)
        except Exception:                                 # Chrome missing or busy: the next check tries again
            app.logger.exception("[daily report] couldn't make the report for %s", day)
            break
    return done
