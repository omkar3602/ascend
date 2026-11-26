"""Put spreadsheet rows on the board as leads under To reach out: the "Add to
leads" code that /import's confirm step always ran. Discover's Keep runs the
same code for one row at a time.

Companies are matched on the normalised name, openings on their link (or, with
no link, the company + title), and people on email, LinkedIn link or (with
neither) name, so adding the same row twice never duplicates anything.
"""
from apps.leadpursuit.ats_boards import ats_name
from apps.leadpursuit.db import db
from apps.leadpursuit.models import RUN_COMPLETED, Company, Contact, JobOpening, SearchRun
from apps.leadpursuit.routes.leads import _dedupe_key
from apps.leadpursuit.services import dedupe, import_sheet


def _find_contact(company, person):
    """The company's existing person with this email or LinkedIn link, or - for
    someone with neither - the same name."""
    query = Contact.query.filter_by(company_id=company.id)
    if person["email"]:
        found = query.filter(Contact.email == person["email"]).first()
        if found:
            return found
    if person["linkedin"]:
        found = query.filter(db.func.lower(Contact.linkedin_url) == person["linkedin"].lower()).first()
        if found:
            return found
    if not (person["email"] or person["linkedin"]):
        return query.filter(db.func.lower(Contact.full_name) == person["name"].lower()).first()
    return None


def add_groups(groups, label):
    """Add each import_sheet.Group to the board. label names the source on the
    company page (the file name). Returns [(company, [contact ids])]; the
    caller commits."""
    created = []
    for group in groups:
        company = dedupe.find_exact_company(group.company)
        if company is None:
            company = Company(name=group.company, normalized_name=dedupe.normalize_company_name(group.company))
            db.session.add(company)
            db.session.flush()

        has_opening = bool(group.url or group.title)
        run = SearchRun(
            company_id=company.id, kind="import", query_text=label, status=RUN_COMPLETED,
            contacts_found=len(group.contacts), openings_found=1 if has_opening else 0,
        )
        run.finished_at = run.started_at
        db.session.add(run)
        db.session.flush()

        opening = None
        if has_opening:
            if group.url:
                opening = JobOpening.query.filter_by(company_id=company.id, url=group.url).first()
            else:   # a role name with no link: one opening per company + title
                opening = JobOpening.query.filter(
                    JobOpening.company_id == company.id, JobOpening.url.is_(None),
                    db.func.lower(JobOpening.title) == group.title.lower()).first()
            if opening is None:
                opening = JobOpening(
                    search_run_id=run.id, company_id=company.id, source="import",
                    title=(group.title or f"Opening at {company.name}")[:500],
                    url=group.url or None, source_board=ats_name(group.url) if group.url else None,
                )
                db.session.add(opening)
                db.session.flush()
            elif group.title and opening.title.startswith("Opening at "):
                opening.title = group.title[:500]

        contact_ids = []
        for person in group.contacts:
            contact = _find_contact(company, person)
            if contact is None:
                first, last = import_sheet.split_name(person["name"])
                contact = Contact(
                    company_id=company.id, first_surfaced_run_id=run.id,
                    dedupe_key=_dedupe_key(person["name"], person["email"], person["linkedin"]),
                    first_name=first or None, last_name=last or None,
                    full_name=person["name"] or None, title=person.get("title") or None,
                    email=person["email"] or None, linkedin_url=person["linkedin"] or None,
                    email_source="import" if person["email"] else None,
                    email_status="provided" if person["email"] else None,
                    via=("both" if person["email"] and person["linkedin"]
                         else "email" if person["email"] else "linkedin" if person["linkedin"] else None),
                )
                db.session.add(contact)
                db.session.flush()
            else:
                if person["name"] and not contact.full_name:
                    first, last = import_sheet.split_name(person["name"])
                    contact.first_name, contact.last_name, contact.full_name = first or None, last or None, person["name"]
                if person.get("title") and not contact.title:
                    contact.title = person["title"][:255]
                if person["email"] and not contact.email:
                    contact.email, contact.email_source, contact.email_status = person["email"], "import", "provided"
                if person["linkedin"] and not contact.linkedin_url:
                    contact.linkedin_url = person["linkedin"]
            contact_ids.append(contact.id)

        created.append((company, contact_ids))
    return created
