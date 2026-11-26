"""Find startups: browse YC companies that are hiring and add the ones you
like to the leads board, where they wait under "To reach out" until you
add a person."""
import requests
from flask import Blueprint, flash, redirect, render_template, request, url_for

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Company
from apps.leadpursuit.services import dedupe, startup_search

startups_bp = Blueprint("startups", __name__, url_prefix="/startups")

WHERE_CHOICES = [("us", "United States"), ("us_or_remote", "US or remote"), ("remote", "Remote"), ("any", "Anywhere")]
TEAM_CHOICES = [("", "Any size"), ("10", "≤ 10 people"), ("50", "≤ 50 people"), ("200", "≤ 200 people")]


@startups_bp.route("")
def index():
    q = (request.args.get("q") or "").strip()
    where = request.args.get("where") or "us"
    max_team = request.args.get("team", type=int)
    since = request.args.get("since", type=int)
    error, rows, total = None, [], 0
    try:
        rows, total = startup_search.search(q=q, where=where, max_team=max_team, since_year=since)
    except (requests.RequestException, ValueError, OSError) as exc:
        error = f"Couldn't load the YC list: {exc}"
    added = {c.normalized_name for c in Company.query.with_entities(Company.normalized_name)}
    for row in rows:
        row["added"] = dedupe.normalize_company_name(row["name"]) in added
    return render_template(
        "leadpursuit/startups/index.html", rows=rows, total=total, error=error,
        q=q, where=where, team=str(max_team or ""), since=since,
        where_choices=WHERE_CHOICES, team_choices=TEAM_CHOICES,
    )


@startups_bp.route("/add", methods=["POST"])
def add():
    slug = request.form.get("slug") or ""
    try:
        row = startup_search.find(slug)
    except (requests.RequestException, ValueError, OSError):
        row = None
    if row is None:
        flash("Couldn't find that startup in the YC list.", "error")
        return redirect(request.referrer or url_for("startups.index"))
    company = dedupe.find_exact_company(row["name"])
    if company is None:
        company = Company(name=row["name"], normalized_name=dedupe.normalize_company_name(row["name"]))
        db.session.add(company)
    company.domain = company.domain or row["domain"]
    company.careers_url = company.careers_url or row["jobs_url"]
    db.session.commit()
    flash(f"Added {row['name']}. Add a person from its card under To reach out.", "info")
    return redirect(request.referrer or url_for("startups.index"))
