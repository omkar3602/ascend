from apps.leadpursuit.db import db
from apps.leadpursuit.models import Company
from apps.leadpursuit.services.dedupe import find_exact_company, normalize_company_name


def test_normalize_strips_case_punctuation_and_legal_suffixes():
    assert normalize_company_name("Stripe, Inc.") == "stripe"
    assert normalize_company_name("  ACME Corp ") == "acme"
    assert normalize_company_name("Snowflake Computing LLC") == "snowflake computing"
    assert normalize_company_name("Procter & Gamble Co.") == "procter and gamble"


def test_normalize_never_strips_the_only_token():
    assert normalize_company_name("Labs") == "labs"
    assert normalize_company_name("Group Inc") == "group"


def test_exact_match_ignores_spelling_noise(app):
    db.session.add(Company(name="Stripe", normalized_name="stripe", on_leads_board=True))
    db.session.commit()
    assert find_exact_company("stripe, inc.").name == "Stripe"
    assert find_exact_company("Shopify") is None



def test_domain_of_a_website():
    """Moved from the YC search (Phase 7, #42); the company and lead edit forms use it."""
    from apps.leadpursuit.services.dedupe import domain_of
    assert domain_of("https://www.Acme.io/jobs") == "acme.io"
    assert domain_of("https://lumen.dev") == "lumen.dev"
    assert domain_of("") is None and domain_of(None) is None
