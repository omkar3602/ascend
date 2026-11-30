from collections import Counter

from flask import Blueprint, abort, render_template, request

from apps.autoapply.db import db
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
                           latest=latest, since=totals.get(run.id, {}))
