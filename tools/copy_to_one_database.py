"""Phase 3, once: copy both SQLite databases into the one database.

    python tools/copy_to_one_database.py                  (the live files, into DATABASE_URL)
    python tools/copy_to_one_database.py --dry-run        (everything, then roll back)

Run it with the service stopped, after `flask db upgrade` has built the empty
schema (docs/runbooks/phase-3-postgres.md has the whole sequence). It reads
the SQLite files read-only and writes only to DATABASE_URL, in one transaction:
any error, or any count that doesn't match, rolls the lot back.

What goes where:
    emailsender.db  companies         -> companies (same ids, on_leads_board)
                    search_runs, contacts, lead_activities, discovery_runs,
                    candidates        -> the same tables, same ids
                    job_openings      -> job_postings (source import/manual, new ids)
    jobs.db         jobs              -> job_postings (same ids) + applications (channel auto)
                    auto_apply_runs, auto_apply_decisions, push_subscriptions
                                      -> the same tables, same ids
    TailorKit's instance/outputs/<id>/job.json -> resume_versions

AutoApply's free-text company names are matched to companies by LeadPursuit's
normalised name; names with no match become new companies, off the leads
board. The report at the end lists likely duplicates for you to merge on the
company page. Nothing is ever written to the SQLite files.
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sqlalchemy import Boolean, Date, DateTime, func, insert, select, text  # noqa: E402

COPIED_AS_IS = {
    "leadpursuit": ["search_runs", "contacts", "lead_activities", "discovery_runs", "candidates"],
    "autoapply": ["auto_apply_runs", "auto_apply_decisions", "push_subscriptions"],
}
POSTING_FIELDS = ["source", "external_id", "title", "location", "work_mode", "posted_label", "tags",
                  "description", "raw_json", "posted_at", "years_min", "sponsorship", "created_at"]
APPLICATION_FIELDS = ["status", "status_message", "status_changed_at", "match_score", "tsenta_job_id",
                      "tsenta_application_id"]


class CountMismatch(Exception):
    pass


def _read(path, table):
    """Every row of a table in a SQLite file, opened read-only."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]  # noqa: S608 - our table names
    finally:
        conn.close()


# Dropped since (0008): the old files still have them, always empty.
DROPPED = {("search_runs", "drafts_created"), ("search_runs", "step_log")}


def _convert(table, row):
    """SQLite keeps datetimes as text and booleans as 0/1; give the target real values."""
    out = {}
    for name, value in row.items():
        if (table.name, name) in DROPPED:
            continue
        column = table.c.get(name)
        if column is None:
            raise KeyError(f"{table.name}.{name} has no column in the new schema")
        if isinstance(value, str) and isinstance(column.type, DateTime):
            value = datetime.fromisoformat(value)
        elif isinstance(value, str) and isinstance(column.type, Date):
            value = date.fromisoformat(value)
        elif value is not None and isinstance(column.type, Boolean):
            value = bool(value)
        out[name] = value
    return out


def _reset_sequence(conn, table):
    """Postgres: after rows with explicit ids, the next id must come after them."""
    if conn.dialect.name == "postgresql":
        conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "  # noqa: S608 - our table names
                          f"COALESCE((SELECT MAX(id) FROM {table}), 1), "
                          f"(SELECT MAX(id) FROM {table}) IS NOT NULL)"))


def copy(conn, jobs_db, emailsender_db, outputs_dir):
    """Copy everything over one connection, inside the caller's transaction.
    Returns the report: {"counts": [(what, source, target)], "review": [...]}."""
    from core import companies
    from core.db import db
    from core.models import Application, Company, JobPosting, ResumeVersion

    tables = db.metadata.tables
    counts = []

    def check(what, expected, table, where=None):
        query = select(func.count()).select_from(table)
        if where is not None:
            query = query.where(where)
        got = conn.execute(query).scalar()
        counts.append((what, expected, got))
        if got != expected:
            raise CountMismatch(f"{what}: {expected} in the SQLite file, {got} copied")

    # 1. LeadPursuit's companies, ids kept: they're all on the leads board.
    lead_companies = _read(emailsender_db, "companies")
    for row in lead_companies:
        conn.execute(insert(Company.__table__).values(**_convert(Company.__table__, row), on_leads_board=True))
    _reset_sequence(conn, "companies")
    check("LeadPursuit companies", len(lead_companies), Company.__table__)
    lead_names = {row["normalized_name"] for row in lead_companies}

    # 2. LeadPursuit's other tables, as they are.
    for name in COPIED_AS_IS["leadpursuit"]:
        rows = _read(emailsender_db, name)
        for row in rows:
            conn.execute(insert(tables[name]).values(**_convert(tables[name], row)))
        _reset_sequence(conn, name)
        check(name, len(rows), tables[name])

    # 3. AutoApply's jobs: each is a posting (same id) and its auto application.
    postings, applications = JobPosting.__table__, Application.__table__
    jobs = _read(jobs_db, "jobs")
    matched, created = set(), set()
    for job in jobs:
        company_id = companies.ensure_id(conn, job["company"]) if job["company"] else None
        key = companies.normalize_company_name(job["company"])
        if key in lead_names:
            matched.add(key)
        elif key:
            created.add(key)
        posting = {field: job[field] for field in POSTING_FIELDS}
        posting.update(id=job["id"], url=job["job_url"], company_name=job["company"], company_id=company_id)
        conn.execute(insert(postings).values(**_convert(postings, posting)))
        application = {field: job[field] for field in APPLICATION_FIELDS}
        application.update(posting_id=job["id"], channel="auto", queued_by=job["applied_via"],
                           created_at=job["status_changed_at"] or job["created_at"])
        conn.execute(insert(applications).values(**_convert(applications, application)))
    _reset_sequence(conn, "job_postings")
    _reset_sequence(conn, "applications")
    check("AutoApply jobs (postings)", len(jobs), postings)
    check("AutoApply jobs (auto applications)", len(jobs), applications, applications.c.channel == "auto")

    # 4. LeadPursuit's roles become postings too (new ids; nothing pointed at the old ones).
    openings = _read(emailsender_db, "job_openings")
    names = {row["id"]: row["name"] for row in lead_companies}
    for row in openings:
        conn.execute(insert(postings).values(
            company_id=row["company_id"], company_name=names.get(row["company_id"]), source=row["source"],
            title=row["title"], url=row["url"], location=row["location"], description=row["description_snippet"],
            created_at=datetime.fromisoformat(row["created_at"]),
        ))
    check("LeadPursuit roles", len(openings), postings, postings.c.source.in_(("import", "manual")))

    # 5. AutoApply's other tables, as they are.
    for name in COPIED_AS_IS["autoapply"]:
        rows = _read(jobs_db, name)
        for row in rows:
            conn.execute(insert(tables[name]).values(**_convert(tables[name], row)))
        _reset_sequence(conn, name)
        check(name, len(rows), tables[name])

    # 6. One resume_versions row per TailorKit run folder.
    runs = []
    for folder in sorted(os.listdir(outputs_dir)) if os.path.isdir(outputs_dir) else []:
        try:
            with open(os.path.join(outputs_dir, folder, "job.json")) as fh:
                runs.append(json.load(fh))
        except (OSError, ValueError):
            continue
    for job in runs:
        local = datetime.fromisoformat(job["created_at"])
        conn.execute(insert(ResumeVersion.__table__).values(
            run_id=job["id"], parent_run_id=job.get("parent_id"), base_label=job.get("base_label"),
            company_id=companies.ensure_id(conn, job["company"]) if job.get("company") else None,
            company_name=job.get("company") or None, role=job.get("role") or None, status=job["status"],
            created_at=_utc(local),
        ))
    check("TailorKit runs", len(runs), ResumeVersion.__table__)
    _reset_sequence(conn, "companies")

    # The companies this copy added are dated when the suite first met them, not today.
    first_seen = func.coalesce(
        select(func.min(postings.c.created_at)).where(postings.c.company_id == Company.__table__.c.id).scalar_subquery(),
        select(func.min(ResumeVersion.__table__.c.created_at))
        .where(ResumeVersion.__table__.c.company_id == Company.__table__.c.id).scalar_subquery(),
        Company.__table__.c.created_at)
    conn.execute(Company.__table__.update().where(~Company.__table__.c.on_leads_board)
                 .values(created_at=first_seen, updated_at=first_seen))

    return {"counts": counts, "matched": sorted(matched), "created": sorted(created),
            "review": _review(conn, lead_names)}


def _utc(local_naive):
    from datetime import timezone

    return local_naive.astimezone(timezone.utc).replace(tzinfo=None)


def _review(conn, lead_names):
    """Likely duplicates to merge by hand: a LeadPursuit company and another
    company whose name starts with the same word ("meta" and "meta platforms")."""
    from core.models import Company

    rows = conn.execute(select(Company.__table__.c.id, Company.__table__.c.name, Company.__table__.c.normalized_name)).all()
    pairs = []
    for lead in [r for r in rows if r.normalized_name in lead_names]:
        first = lead.normalized_name.split()[0]
        for other in rows:
            if other.id == lead.id or other.normalized_name in lead_names:
                continue
            if other.normalized_name.split()[0] == first:
                pairs.append((lead.name, other.name))
    return sorted(pairs)


def _target_is_empty(conn):
    from core.db import db

    for table in db.metadata.sorted_tables:
        if conn.execute(select(func.count()).select_from(table)).scalar():
            return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--autoapply", default=os.path.join(ROOT, "apps", "autoapply", "instance", "jobs.db"))
    parser.add_argument("--leadpursuit", default=os.path.join(ROOT, "apps", "leadpursuit", "instance", "emailsender.db"))
    parser.add_argument("--dry-run", action="store_true", help="copy and check everything, then roll it back")
    args = parser.parse_args(argv)

    from app import create_app
    from apps.tailorkit import config as tailorkit_config
    from core import migrations
    from core.db import db

    for path in (args.autoapply, args.leadpursuit):
        if not os.path.exists(path):
            print(f"not found: {path}", file=sys.stderr)
            return 1
    app = create_app(background=False)
    current, head = migrations.status(app)
    if current != head:
        print(f"the database is at {current or 'no revision'}, not {head}: run `flask db upgrade` first", file=sys.stderr)
        return 1
    with app.app_context():
        with db.engine.connect() as conn:
            if not _target_is_empty(conn):
                print("the database already has rows - this copy runs once, into an empty schema", file=sys.stderr)
                return 1
            conn.rollback()   # end the check's read; the copy is one transaction of its own
            transaction = conn.begin()
            try:
                report = copy(conn, args.autoapply, args.leadpursuit, tailorkit_config.OUTPUTS_DIR)
            except Exception as exc:
                transaction.rollback()
                print(f"copy failed, nothing was kept: {exc}", file=sys.stderr)
                return 1
            if args.dry_run:
                transaction.rollback()
            else:
                transaction.commit()

    width = max(len(what) for what, _, _ in report["counts"])
    print(f"{'what':<{width}}  sqlite  copied")
    for what, source, target in report["counts"]:
        print(f"{what:<{width}}  {source:>6}  {target:>6}")
    print(f"\nAutoApply company names matching a LeadPursuit company: {len(report['matched'])}")
    print(f"New companies from AutoApply's names (off the leads board): {len(report['created'])}")
    if report["review"]:
        print("\nWorth a look (same first word; merge on the company page if they're one company):")
        for lead, other in report["review"]:
            print(f"  {lead}  <->  {other}")
    print("\nDry run: everything was rolled back." if args.dry_run else "\nDone. Nothing was written to the SQLite files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
