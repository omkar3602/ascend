"""#154: an opening whose posting time can't be verified gets its age from its first sighting,
when that sighting came right after the previous run that saw the same source."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from apps.autoapply.automation import filters, seen
from apps.autoapply.automation.filters import Candidate
from apps.autoapply.db import db
from apps.autoapply.models import AutoApplyDecision, SeenOpening
from apps.autoapply.tests.test_auto_apply_run import FakeClient, app, go, scraper_job  # noqa: F401  (app is a fixture)

NOW = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)   # a Tuesday, noon New York
NAIVE_NOW = NOW.replace(tzinfo=None)
REPOST = "Reposted 2 hours ago"


def cand(n=1, source="jobright", label=REPOST, url=None, **kw):
    return Candidate(source=source, title="Software Engineer", company=f"Beta{n}", url=url or f"https://beta{n}.example/apply/{n}",
                     locations=["New York, NY"], posted_label=label, **kw)


# ------------------------------------------------------------------ the rule (no database)

def test_without_a_first_sighting_the_rule_is_unchanged():
    reason = filters.rule_recency(cand(), NOW)
    assert reason.startswith("posting time can't be verified: 'Reposted 2 hours ago' - reposted")
    assert "first seen" not in reason


def test_first_seen_just_now_after_a_recent_run_passes():
    assert filters.rule_recency(cand(first_seen_at=NAIVE_NOW, first_seen_fresh=True), NOW) is None


def test_first_seen_inside_3_hours_still_passes():
    c = cand(first_seen_at=NAIVE_NOW - timedelta(hours=2, minutes=59), first_seen_fresh=True)
    assert filters.rule_recency(c, NOW) is None


def test_first_seen_over_3_hours_ago_is_old():
    reason = filters.rule_recency(cand(first_seen_at=NAIVE_NOW - timedelta(hours=4), first_seen_fresh=True), NOW)
    assert reason.startswith("first seen 4.0h ago (") and reason.endswith("over the 3h limit")


def test_first_seen_days_ago_says_days():
    reason = filters.rule_recency(cand(first_seen_at=NAIVE_NOW - timedelta(days=3), first_seen_fresh=True), NOW)
    assert reason.startswith("first seen 3 days ago")


def test_first_seen_after_a_gap_stays_skipped_and_says_why():
    reason = filters.rule_recency(cand(first_seen_at=NAIVE_NOW, first_seen_fresh=False), NOW)
    assert reason.startswith("posting time can't be verified: 'Reposted 2 hours ago'")
    assert reason.endswith("first seen 0.0h ago after a gap in runs, so its age is unknown")


def test_a_real_posting_time_always_wins_over_a_first_sighting():
    old = cand(label=None, posted_at=NOW - timedelta(hours=5), first_seen_at=NAIVE_NOW, first_seen_fresh=True)
    assert "over the 3h limit" in filters.rule_recency(old, NOW)
    labelled = cand(label="5 hours ago", first_seen_at=NAIVE_NOW, first_seen_fresh=True)
    assert "over the 3h limit" in filters.rule_recency(labelled, NOW)


def test_no_posting_time_at_all_works_the_same_way():
    assert filters.rule_recency(cand(label=None, first_seen_at=NAIVE_NOW, first_seen_fresh=True), NOW) is None
    assert "no posting time" in filters.rule_recency(cand(label=None), NOW)


def test_the_age_column_uses_a_trusted_first_sighting_only():
    assert filters.estimated_age(cand(first_seen_at=NAIVE_NOW - timedelta(minutes=30), first_seen_fresh=True), NOW) == timedelta(minutes=30)
    assert filters.estimated_age(cand(first_seen_at=NAIVE_NOW - timedelta(minutes=30), first_seen_fresh=False), NOW) is None


# ------------------------------------------------------------------ recording sightings

def _pass(cands, now):
    seen.note(cands, now)
    db.session.commit()
    return cands


def test_the_first_pass_only_records_so_nothing_counts_as_new(app):
    (c,) = _pass([cand(1)], NOW)
    assert c.first_seen_at == NAIVE_NOW and c.first_seen_fresh is False
    row = SeenOpening.query.one()
    assert (row.url_key, row.source, row.company, row.fresh) == ("beta1.example/apply/1", "jobright", "Beta1", False)


def test_an_opening_new_since_the_last_hourly_run_is_fresh(app):
    _pass([cand(1)], NOW)
    old, new = _pass([cand(1), cand(2)], NOW + timedelta(hours=1))
    assert (old.first_seen_at, old.first_seen_fresh) == (NAIVE_NOW, False)          # keeps its first sighting
    assert (new.first_seen_at, new.first_seen_fresh) == (NAIVE_NOW + timedelta(hours=1), True)
    assert SeenOpening.query.filter_by(url_key="beta1.example/apply/1").one().last_seen_at == NAIVE_NOW + timedelta(hours=1)


def test_after_a_gap_a_new_opening_is_not_fresh(app):
    _pass([cand(1)], NOW)
    (new,) = _pass([cand(2)], NOW + timedelta(hours=7))          # overnight, a weekend, a failed source
    assert new.first_seen_fresh is False


def test_the_gap_is_judged_per_source(app):
    _pass([cand(1, source="jobright"), cand(2, source="simplify")], NOW)
    _pass([cand(3, source="simplify")], NOW + timedelta(hours=1))                 # JobRight failed this hour
    jobright, simplify = _pass([cand(4, source="jobright"), cand(5, source="simplify")], NOW + timedelta(hours=2))
    assert jobright.first_seen_fresh is False and simplify.first_seen_fresh is True


def test_the_same_opening_with_tracking_parameters_is_one_sighting(app):
    _pass([cand(1, url="https://www.beta1.example/apply/1/?utm_source=x")], NOW)
    (again,) = _pass([cand(1, url="https://beta1.example/apply/1")], NOW + timedelta(hours=1))
    assert SeenOpening.query.count() == 1 and again.first_seen_at == NAIVE_NOW


def test_an_opening_without_a_url_is_not_recorded(app):
    (c,) = _pass([cand(1, url=" ")], NOW)
    assert SeenOpening.query.count() == 0 and c.first_seen_at is None


def test_trouble_recording_never_fails_the_run(app, monkeypatch):
    monkeypatch.setattr(seen, "_note", lambda cands, now: (_ for _ in ()).throw(RuntimeError("db trouble")))
    c = cand(1, first_seen_at=NAIVE_NOW, first_seen_fresh=True)
    seen.note([c], NOW)
    assert c.first_seen_at is None and c.first_seen_fresh is False


# ------------------------------------------------------------------ a whole run

def _repost_job(n):
    return scraper_job(n, source="jobright", posted_label=REPOST, raw_json=json.dumps({}))


def test_runs_shortlist_an_unseen_repost_and_skip_a_seen_one(app):
    first = _repost_job(1)
    go(app, FakeClient(True))                                    # first run after the upgrade: records only
    d1 = AutoApplyDecision.query.filter_by(job_id=None, url=first.job_url).order_by(AutoApplyDecision.id.desc()).first()
    assert d1.verdict == "skip" and "after a gap in runs" in d1.reason

    # An hour later (moved back so the run's real clock sees the gap as an hour): a new repost appears.
    for row in SeenOpening.query:
        row.first_seen_at -= timedelta(hours=1)
        row.last_seen_at -= timedelta(hours=1)
    db.session.commit()
    second = _repost_job(2)
    run = go(app, FakeClient(True))
    by_url = {d.url: d for d in AutoApplyDecision.query.filter_by(run_id=run.id)}
    assert by_url[second.job_url].verdict == "pass" and by_url[second.job_url].action == "would_apply"
    assert by_url[second.job_url].age_minutes == 0
    assert by_url[first.job_url].verdict == "skip" and "after a gap in runs" in by_url[first.job_url].reason


def test_a_run_records_every_source(app):
    from apps.autoapply.tests.test_auto_apply_run import feed_row
    scraper_job(1)
    go(app, FakeClient(True, rows=[feed_row(1)]))
    assert {r.source for r in SeenOpening.query} == {"tsenta", "simplify"}


def test_a_run_still_works_before_the_migration(app):
    """Code pulled before ./ascend migrate: no seen_openings table yet."""
    SeenOpening.__table__.drop(db.engine)
    job = _repost_job(1)
    run = go(app, FakeClient(True))
    assert run.status == "done"
    d = AutoApplyDecision.query.filter_by(run_id=run.id, url=job.job_url).one()
    assert d.verdict == "skip" and d.reason.startswith("posting time can't be verified")
