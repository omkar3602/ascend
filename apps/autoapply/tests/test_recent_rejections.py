"""#162: AutoApply skips a company for two weeks after it sends you a rejection email."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from apps.autoapply import config as cfg
from apps.autoapply.automation import filters
from apps.autoapply.automation import rejections
from apps.autoapply.automation import tsenta_mcp as tm
from apps.autoapply.automation.filters import Candidate, Rejection
from apps.autoapply.automation.tsenta_oauth import NeedsLogin
from apps.autoapply.models import AutoApplyDecision
from apps.autoapply.tests.test_auto_apply_run import FakeClient, app, feed_row, go, no_rejections_left, scraper_job  # noqa: F401 - app and no_rejections_left are fixtures
from apps.autoapply.tests.test_tsenta_mcp import client as mcp_client

NOW = datetime(2026, 12, 11, 21, 0, tzinfo=timezone.utc)


def email(company=None, days_ago=1.0, sender=None, subject="Your application", now=None):
    at = (now or datetime.now(timezone.utc)) - timedelta(days=days_ago)
    return {"receivedAt": at.isoformat(), "fromName": sender, "subject": subject,
            "application": {"companyName": company} if company else None}


def skip(company, *rejected, now=NOW):
    filters.set_recent_rejections(rejected)
    return filters.rule_recent_rejection(Candidate(source="tsenta", title="Software Engineer", company=company), now)


# ------------------------------------------------------------------ the rule

def test_a_company_is_skipped_for_14_days_after_its_rejection():
    at = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
    rejected = Rejection(at=at, company="Comcast")
    assert skip("Comcast", rejected) == "Comcast sent you a rejection on Dec 9 - skipped until Dec 23"
    assert skip("Comcast", rejected, now=at + timedelta(days=14) - timedelta(minutes=1))
    assert skip("Comcast", rejected, now=at + timedelta(days=14)) is None


def test_the_latest_rejection_counts_whatever_order_they_come_in():
    old, new = Rejection(NOW - timedelta(days=13), "Acme"), Rejection(NOW - timedelta(days=2), "Acme Inc.")
    assert "on Dec 9" in skip("ACME", old, new) and "on Dec 9" in skip("ACME", new, old)


def test_only_the_same_company_is_skipped():
    rejected = Rejection(NOW, "Capital One")
    assert skip("Capital One, Inc.", rejected)
    assert skip("Capital Group", rejected) is None
    assert skip(None, rejected) is None and skip("", rejected) is None


@pytest.mark.parametrize("company, text, hit", [
    ("CVS Health", "Colleague Zone | Thank you for your interest in CVS Health", True),
    ("Global Payments Inc.", "Global Payments | Your Application with Global Payments, Inc.", True),
    ("Klaviyo", "Update on AI Engineer I role at Klaviyo", True),
    ("Freshworks Inc", "Freshworks Hiring Team | Thank you for your interest in ​Freshworks​", True),
    ("Target", "Update on your target role", False),              # the word, not the company
    ("Meta", "Metabase Hiring Team | Your application", False),    # part of a longer name
    ("Box", "Box Hiring Team | Your application", False),          # too short to be sure
    ("Health", "Thank you for your interest in CVS health", False),
    ("Data Corp Systems", "Data Systems | Your application", False),
])
def test_an_email_not_matched_to_an_application_is_read_by_its_sender_and_subject(company, text, hit):
    assert bool(skip(company, Rejection(NOW, None, text))) is hit


# ------------------------------------------------------------------ reading the inbox

def test_every_page_of_rejections_is_read():
    pages = {1: [1, 2], 2: [3]}
    c = mcp_client({"list-inbox-messages": lambda a: {"messages": pages[a["page"]], "pagination": {"totalPages": 2}}})
    assert c.inbox_messages("REJECTION", since_days=14) == [1, 2, 3]
    assert [(name, a["category"], a["sinceDays"], a["page"]) for name, a, _ in c._call.calls] == [
        ("list-inbox-messages", "REJECTION", 14, 1), ("list-inbox-messages", "REJECTION", 14, 2)]


def test_a_message_becomes_a_rejection():
    matched = rejections.from_message(email("Boomi", sender="Boomi Hiring", now=NOW))
    assert matched.company == "Boomi" and matched.text == "" and matched.at == NOW - timedelta(days=1)
    unmatched = rejections.from_message(email(sender="Tesla", subject="Thank you", now=NOW))
    assert unmatched.company is None and unmatched.text == "Tesla | Thank you"
    assert rejections.from_message({"subject": "no date"}) is None


# ------------------------------------------------------------------ the pass

def test_a_pass_skips_rejected_companies_from_every_source_and_applies_to_the_rest(app, monkeypatch):
    monkeypatch.setattr(cfg, "dry_run", lambda: False)
    scraper_job(1)                                          # Beta1, from Simplify
    client = FakeClient(True, rows=[feed_row(1), feed_row(2), feed_row(3, title="Marketing Manager", companyName="Acme1")])
    client.rejection_rows = [email("Acme1 LLC"), email("Beta1"), email("Acme2", days_ago=15)]
    run = go(app, client)
    assert client.applied_ids == ["t2"] and client.applied_urls == []
    assert json.loads(run.skipped_json) == {"recent-rejection": 2, "title": 1}      # a job that didn't fit anyway keeps its own reason
    reasons = [d.reason for d in AutoApplyDecision.query.filter_by(category="recent-rejection")]
    assert len(reasons) == 2 and all("sent you a rejection on" in r for r in reasons)


def test_when_the_inbox_cant_be_read_the_last_list_is_used_and_the_run_says_so(app):
    ok = FakeClient(True, rows=[feed_row(1)])
    ok.rejection_rows = [email("Acme1"), email(sender="Acme Two Hiring Team")]
    go(app, ok)

    class Broken(FakeClient):
        def inbox_messages(self, category, *, since_days):
            raise tm.TsentaError("inbox down")
    run = go(app, Broken(True, rows=[feed_row(1), feed_row(2, companyName="Acme Two"), feed_row(3)]))
    assert run.status == "done" and run.would_apply == 1 and json.loads(run.skipped_json) == {"recent-rejection": 2}
    assert "rejection emails unavailable (inbox down): used the list read" in run.message


def test_with_no_list_at_all_the_run_still_goes_on(app):
    class Broken(FakeClient):
        def inbox_messages(self, category, *, since_days):
            raise tm.TsentaError("inbox down")
    run = go(app, Broken(True, rows=[feed_row(1)]))
    assert run.would_apply == 1 and "recently rejected companies were not skipped" in run.message


def test_an_expired_sign_in_while_reading_the_inbox_ends_the_run(app):
    class Dead(FakeClient):
        def inbox_messages(self, category, *, since_days):
            raise NeedsLogin("expired")
    assert go(app, Dead(True, rows=[feed_row(1)])).status == "needs_login"
