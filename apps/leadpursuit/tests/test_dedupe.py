from datetime import datetime

from db import db
from models import Company, SearchRun
from services.dedupe import (
    contact_dedupe_key,
    find_exact_company,
    find_similar_companies,
    normalize_company_name,
)


def test_normalize_strips_case_punctuation_and_legal_suffixes():
    assert normalize_company_name("Stripe, Inc.") == "stripe"
    assert normalize_company_name("  ACME Corp ") == "acme"
    assert normalize_company_name("Snowflake Computing LLC") == "snowflake computing"
    assert normalize_company_name("Procter & Gamble Co.") == "procter and gamble"


def test_normalize_never_strips_the_only_token():
    assert normalize_company_name("Labs") == "labs"
    assert normalize_company_name("Group Inc") == "group"


def test_exact_match_ignores_spelling_noise(app):
    db.session.add(Company(name="Stripe", normalized_name="stripe"))
    db.session.commit()
    assert find_exact_company("stripe, inc.").name == "Stripe"
    assert find_exact_company("Shopify") is None


def test_similar_matches_near_misses_but_not_exact_or_unrelated(app):
    db.session.add_all(
        [
            Company(name="Stripe", normalized_name="stripe"),
            Company(name="Shopify", normalized_name="shopify"),
        ]
    )
    db.session.commit()
    similar = find_similar_companies("Stripe Payments")
    assert [c.name for c, _ in similar] == ["Stripe"]
    # An exact match is handled elsewhere, never suggested as "similar".
    assert find_similar_companies("stripe") == []
    assert find_similar_companies("Datadog") == []


def test_contact_dedupe_key_prefers_apollo_id():
    assert contact_dedupe_key("abc123", "Jane", "Doe") == "apollo:abc123"
    assert contact_dedupe_key(None, " Jane ", "DOE") == "name:jane|doe"
