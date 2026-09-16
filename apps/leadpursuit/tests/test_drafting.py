from services.drafting import _ensure_placeholder, build_prompt, instantiate

PROFILE = {"full_name": "Omkar J", "headline": "SWE", "skills": ["Python"], "experience": [], "outreach_notes": "New grad roles"}
COMPANY = {"name": "Stripe", "domain": "stripe.com"}


def test_prompt_is_about_the_role_not_a_recruiter():
    prompt = build_prompt(PROFILE, COMPANY, {"title": "Backend Engineer, New Grad", "url": "https://x"})
    assert "Backend Engineer, New Grad" in prompt
    assert "Stripe" in prompt and "New grad roles" in prompt
    assert "Recruiter" not in prompt


def test_prompt_without_opening_says_so():
    assert "none - write general" in build_prompt(PROFILE, COMPANY, None)


def test_placeholder_is_guaranteed():
    assert _ensure_placeholder("Hi {first_name},\n\nBody").startswith("Hi {first_name},")
    fixed = _ensure_placeholder("Hi Jane,\n\nBody")
    assert fixed.startswith("Hi {first_name},") and "Jane" not in fixed
    assert _ensure_placeholder("Body with no greeting") == "Hi {first_name},\n\nBody with no greeting"


def test_instantiate_fills_or_falls_back():
    assert instantiate("Hi {first_name},\n\nx", "Jane") == "Hi Jane,\n\nx"
    assert instantiate("Hi {first_name},\n\nx", None) == "Hi there,\n\nx"
    assert instantiate("Hi {first_name},\n\nx", "  ") == "Hi there,\n\nx"
