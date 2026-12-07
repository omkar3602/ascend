"""A throwaway copy of the suite with sample data, for checking UI changes in a browser (#91).

    .venv/bin/python tools/preview.py            # http://127.0.0.1:8799
    .venv/bin/python tools/preview.py --port 8800 --empty

Safe by construction: its own temporary database and settings file (so "Apply for
real" is off), no background jobs, no pushes, no GitHub inbox reads, and never the
live data. Template edits show on reload, with no restart. Ctrl+C stops it; the
temporary folder is left in /tmp for the system to clear.
"""
import argparse
import os
import sys
import tempfile
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="ascend-preview-")

# Before anything reads the environment: never the live database, settings, inbox or instance folders.
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(TMP, 'preview.db')}"
os.environ["ASCEND_SETTINGS_FILE"] = os.path.join(TMP, "settings.json")
os.environ["LEADS_INBOX_TOKEN"] = ""
for _app in ("AUTOAPPLY", "LEADPURSUIT", "TAILORKIT"):
    os.environ[f"{_app}_INSTANCE_DIR"] = os.path.join(TMP, _app.lower())
os.environ.setdefault("SECRET_KEY", "preview")
sys.path.insert(0, ROOT)


def seed():
    """A little of everything, so every page has something on it."""
    from apps.autoapply.models import Job
    from apps.dreamlist import board, discover as openings, imports
    from apps.leadpursuit.models import Contact, SearchRun
    from apps.leadpursuit.services import discover
    from apps.leadpursuit.services.import_sheet import Row
    from core import companies
    from core.db import db
    from core.models import ResumeVersion

    today = date.today()
    # LeadPursuit: a company with two leads (one due a follow-up), and a day of Discover rows.
    acme = companies.get_or_create("Acme")
    acme.on_leads_board = True
    run = SearchRun(company_id=acme.id, kind="import", query_text="leads.xlsx", status="completed")
    db.session.add(run)
    db.session.flush()
    db.session.add_all([
        Contact(company_id=acme.id, first_surfaced_run_id=run.id, dedupe_key="email:ann@acme.example",
                full_name="Ann Lee", title="Technical Recruiter", email="ann@acme.example", stage="contacted",
                follow_up_on=today - timedelta(days=1)),
        Contact(company_id=acme.id, first_surfaced_run_id=run.id, dedupe_key="email:raj@acme.example",
                full_name="Raj Patel", title="Engineering Manager", email="raj@acme.example", stage="reach"),
    ])
    discover.add_rows([
        Row(line=2, company="Versana", url="https://jobs.lever.co/versana/1", name="David Kamp", email="dkamp@versana.example",
            title="DevOps Engineer", linkedin="https://www.linkedin.com/in/davidkamp", person_title="CTO"),
        Row(line=3, company="Cova", url="", name="Jordan Ibe", email="", title="Founding Engineer",
            linkedin="https://www.linkedin.com/in/jordanibe", person_title="Founder"),
        Row(line=4, company="June Automation", url="https://june.example/jobs/1", name="", email="", title="Backend Engineer",
            linkedin="", person_title=""),
    ], today, "sample leads")
    # DreamList: two targets and three cards.
    for name, careers in (("Databricks", "https://www.databricks.com/company/careers"), ("Meta", "https://www.metacareers.com/jobs")):
        imports.add_target(name, careers, "")
    board.add_opening("Databricks", "Software Engineer, Backend", "https://www.databricks.com/company/careers/x/1", "San Francisco, CA")
    board.add_opening("Meta", "Data Engineer", "https://www.metacareers.com/profile/job_details/2/", "Chicago, IL")
    board.add_opening("Acme", "Platform Engineer", "https://acme.example/jobs/3", "Remote, US")
    for n, (company, title, stage) in enumerate([
            ("Databricks", "Data Engineer", "saved"), ("Google", "Software Engineer III", "applied"),
            ("Meta", "Software Engineer, Machine Learning Infrastructure", "applied"), ("Apple", "Backend Engineer", "interviewing"),
            ("Microsoft", "Software Engineer II", "interviewing"), ("Salesforce", "Software Engineer", "offer"), ("Citi", "Data Analyst", "closed")]):
        card, _ = board.add_opening(company, title, f"https://jobs.example/dl/{n}", "New York, NY")
        db.session.flush()
        board.move(card, stage)
        if company == "Meta":   # old enough to be due a nudge
            card.status_changed_at = card.applied_at = datetime.utcnow() - timedelta(days=20)
    for role, where, link in (("Software Engineer, New Grad", "San Francisco, CA", "https://jobs.example/dv/1"),
                              ("Data Engineer I", "New York, NY", "https://jobs.example/dv/2"), ("Backend Engineer", "", "")):
        openings.add("Databricks" if link else "Meta", role, where, link, datetime(today.year, today.month, today.day) if link else None, today)
    # AutoApply: jobs waiting in Swipe mode, and some history.
    for i, (title, company, status) in enumerate([
            ("Software Engineer I", "Affirm", "new"), ("Backend Engineer", "Ramp", "new"), ("Data Engineer", "Plaid", "new"),
            ("Software Engineer", "Stripe", "applied"), ("Sales Lead", "Acme", "passed")]):
        db.session.add(Job(source="simplify", external_id=f"preview-{i}", title=title, company=company,
                           job_url=f"https://jobs.example/{i}", location="New York, NY", status=status,
                           applied_via="auto" if status == "applied" else None,
                           status_changed_at=datetime.utcnow() - timedelta(hours=i)))
    # TailorKit: a resume tailored for Acme (shows on its company page).
    db.session.add(ResumeVersion(run_id="preview-run", company_id=acme.id, company_name="Acme", role="Platform Engineer",
                                 base_label="Software Engineer", status="done", finished_at=datetime.utcnow()))
    # Today so far (#142): Ann messaged today; Google's card was marked applied just now (Meta's is 20 days old).
    from apps.leadpursuit.models import ACT_OUTREACH, LeadActivity
    ann = Contact.query.filter_by(full_name="Ann Lee").one()
    db.session.add(LeadActivity(contact_id=ann.id, kind=ACT_OUTREACH, channel="email", happened_at=datetime.utcnow(), text="Sample message"))
    # Today's Notes card (#155): two open todos, one ticked today, and a scratchpad.
    from today.notes import TodayNote, TodayTodo
    db.session.add_all([TodayTodo(text="Follow up with the Acme recruiter"), TodayTodo(text="Tailor a resume for Globex"),
                        TodayTodo(text="Answer Tsenta's questions", done_at=datetime.utcnow()),
                        TodayNote(id=1, text="Sample note: questions for Friday's call.")])
    db.session.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--empty", action="store_true", help="no sample data")
    args = parser.parse_args()

    from app import create_app
    from core import push
    from core.db import db

    push.send_to_all = lambda title, body, url="/": print(f"[preview] push not sent: {title}: {body}") or (0, 0, 0)
    app = create_app({"SQLALCHEMY_DATABASE_URI": os.environ["DATABASE_URL"], "TEMPLATES_AUTO_RELOAD": True},
                     background=False)
    app.jinja_env.auto_reload = True
    with app.app_context():
        db.create_all()
        if not args.empty:
            seed()
    print(f"[preview] http://127.0.0.1:{args.port}  (throwaway data in {TMP}; Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=args.port, use_reloader=False, load_dotenv=False)   # never a parent folder's .env (#104)


if __name__ == "__main__":
    main()
