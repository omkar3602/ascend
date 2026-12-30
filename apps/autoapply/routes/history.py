from collections import Counter
from datetime import date

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, send_file, url_for

from apps.autoapply.db import db
from apps.autoapply.automation import resume_profiles
from apps.autoapply.models import DECIDED_STATUSES, AutoApplyDecision, AutoApplyRun, Job
from apps.autoapply.scrapers import SOURCES

history_bp = Blueprint("history", __name__, url_prefix="/history")

# applied/apply_failed, not models.DECIDED_STATUSES (passed/applied) - a
# failed auto-apply attempt is exactly the outcome this page exists to
# surface, not something to hide the way the regular history page hides
# "queued"/"applying" in-flight jobs.
# The main history also lists applies that did not go through, so a failure never hides.
HISTORY_STATUSES = DECIDED_STATUSES + ("apply_failed", "needs_review")
AUTO_APPLY_HISTORY_STATUSES = ("applied", "apply_failed", "needs_review", "applying")


# A job's status now -> the decision action it amounts to.
_ACTION_NOW = {"applied": "applied", "applying": "pending", "apply_failed": "failed", "needs_review": "needs_you"}


def _since_the_run(run_ids):
    """Where the applications a run left waiting (on you, or on Tsenta) stand now (#129). The decisions
    themselves keep what happened at the time: the daily and company caps count them.
    Returns ({decision id: (action, message)}, {run id: Counter of the changes to its totals})."""
    rows = (
        db.session.query(AutoApplyDecision.id, AutoApplyDecision.run_id, AutoApplyDecision.action, Job.status, Job.status_message)
        .join(Job, Job.id == AutoApplyDecision.job_id)
        .filter(AutoApplyDecision.run_id.in_(run_ids), AutoApplyDecision.action.in_(("needs_you", "pending")))
    )
    latest, totals = {}, {}
    for decision_id, run_id, before, status, message in rows:
        after = _ACTION_NOW.get(status)
        if after is None or after == before:
            continue
        latest[decision_id] = (after, message)
        change = totals.setdefault(run_id, Counter())
        change["applied" if before == "pending" else before] -= 1       # a run's "applied" includes the ones being sent
        change["applied" if after == "pending" else after] += 1
    return latest, totals


@history_bp.get("")
def history():
    source = request.args.get("source") or None
    status = request.args.get("status") or None

    query = Job.query.filter(Job.status.in_(HISTORY_STATUSES))
    if source:
        query = query.filter(Job.source == source)
    if status:
        query = query.filter(Job.status == status)

    jobs = query.order_by(Job.status_changed_at.desc()).all()
    return render_template(
        "autoapply/history.html",
        jobs=jobs,
        sources=SOURCES,
        selected_source=source,
        selected_status=status,
    )


@history_bp.get("/auto")
def auto_history():
    """Jobs the hourly run (automation/auto_apply_run.py) applied to, as opposed to a
    manual swipe-right/Apply click (Job.applied_via - only set going
    forward from when that column was added, so applies from before then
    won't show up here even if they actually came from the scheduler).
    """
    status = request.args.get("status") or None

    query = Job.query.filter(
        Job.applied_via == "auto", Job.status.in_(AUTO_APPLY_HISTORY_STATUSES)
    )
    if status:
        query = query.filter(Job.status == status)

    jobs = query.order_by(Job.status_changed_at.desc()).all()
    return render_template(
        "autoapply/auto_history.html",
        jobs=jobs,
        selected_status=status,
    )


@history_bp.get("/auto/runs")
def auto_runs():
    """Every scheduler pass, newest first (dry runs included, marked)."""
    from apps.autoapply import today

    runs = AutoApplyRun.query.order_by(AutoApplyRun.started_at.desc()).limit(200).all()
    latest = runs[0] if runs else None
    skipped = sorted(latest.skipped.items(), key=lambda kv: -kv[1]) if latest else []
    return render_template("autoapply/auto_runs.html", runs=runs, summary=today.summary(), skipped=skipped,
                           since=_since_the_run([r.id for r in runs])[1])


@history_bp.get("/auto/runs/<int:run_id>")
def auto_run(run_id):
    """One pass: every candidate with Pass/Skip, the reason, and what was done."""
    run = db.session.get(AutoApplyRun, run_id)
    if run is None:
        abort(404)
    verdict = request.args.get("verdict") or None
    query = run.decisions
    if verdict in ("pass", "skip"):
        query = query.filter(AutoApplyDecision.verdict == verdict)
    decisions = query.order_by(AutoApplyDecision.verdict.desc(), AutoApplyDecision.match_score.desc(), AutoApplyDecision.id).all()
    latest, totals = _since_the_run([run.id])
    return render_template("autoapply/auto_run.html", run=run, decisions=decisions, selected_verdict=verdict,
                           latest=latest, since=totals.get(run.id, {}), resume_label=resume_profiles.label)


# ---------------------------------------------------------------- daily reports (#165)

def _report_day(day):
    try:
        return date.fromisoformat(day)
    except ValueError:
        abort(404)


@history_bp.get("/auto/reports")
def daily_reports():
    """The saved daily reports, newest first, and the finished days that don't have one yet."""
    from apps.autoapply.automation import daily_report
    from core import settings

    return render_template("autoapply/daily_reports.html", reports=daily_report.saved(),
                           missing=list(reversed(daily_report.days_without_report())),
                           today=daily_report.ny_today(), switch_on=settings.get(daily_report.SETTING),
                           keep_days=daily_report.DECISION_KEEP_DAYS, failed=request.args.get("failed"))


@history_bp.get("/auto/reports/<day>.pdf")
def daily_report_pdf(day):
    """A saved report; for today, the report so far, made now and not saved."""
    from apps.autoapply.automation import daily_report

    day = _report_day(day)
    path = daily_report.saved_pdf(day)
    if path:
        return send_file(path, mimetype="application/pdf", download_name=f"autoapply-report-{day}.pdf")
    if day != daily_report.ny_today():
        abort(404)
    try:
        pdf = daily_report.pdf_for(day)
    except Exception as exc:                              # Chrome missing or failing
        return Response(f"Couldn't make the report: {exc}", status=503, mimetype="text/plain")
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="autoapply-report-{day}-so-far.pdf"'})


@history_bp.post("/auto/reports/<day>")
def make_daily_report(day):
    """Make and keep a finished day's report now, instead of waiting for the worker."""
    from apps.autoapply.automation import daily_report

    day = _report_day(day)
    if day not in daily_report.days_without_report():
        abort(404)
    try:
        daily_report.save(day)
    except Exception:
        current_app.logger.exception("[daily report] couldn't make the report for %s", day)
        return redirect(url_for("history.daily_reports", failed=day.isoformat()))
    return redirect(url_for("history.daily_reports"))
