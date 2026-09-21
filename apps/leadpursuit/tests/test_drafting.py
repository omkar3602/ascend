from services import drafting
from services.drafting import _background_line, _intro_line, _subject, build_prompt, draft_role_email, instantiate
from services.llm_schema import PersuasionLine

PROFILE = {"full_name": "Omkar J", "headline": "SWE", "skills": ["Python"], "experience": [], "outreach_notes": "New grad roles"}
COMPANY = {"name": "Stripe", "domain": "stripe.com"}


def test_prompt_is_about_the_role_not_a_recruiter():
    prompt = build_prompt(PROFILE, COMPANY, {"title": "Backend Engineer, New Grad", "url": "https://x"})
    assert "Backend Engineer, New Grad" in prompt
    assert "Stripe" in prompt and "New grad roles" in prompt
    assert "Recruiter" not in prompt


def test_prompt_without_opening_says_so():
    assert "none - write general" in build_prompt(PROFILE, COMPANY, None)


def test_instantiate_fills_or_falls_back():
    assert instantiate("Hi {first_name},\n\nx", "Jane") == "Hi Jane,\n\nx"
    assert instantiate("Hi {first_name},\n\nx", None) == "Hi there,\n\nx"
    assert instantiate("Hi {first_name},\n\nx", "  ") == "Hi there,\n\nx"


# --- fixed template pieces ---------------------------------------------------

def test_intro_line_names_the_opening_when_given():
    assert _intro_line("Stripe", {"title": "Backend Engineer"}) == (
        "I came across the Backend Engineer opening at Stripe and wanted to reach out directly."
    )


def test_intro_line_falls_back_to_general_interest_without_an_opening():
    line = _intro_line("Stripe", None)
    assert "Stripe" in line and "opening" not in line.lower()


def test_background_line_uses_education_and_skills():
    profile = {
        "skills": ["Backend", "Data engineering", "ML/NLP"],
        "education": [{"degree": "MS", "field": "Computer Science", "school": "Stony Brook University"}],
    }
    line = _background_line(profile)
    assert line == (
        "I recently completed my MS in Computer Science at Stony Brook University, "
        "with a background in Backend, Data engineering and ML/NLP."
    )


def test_background_line_falls_back_to_headline_without_education():
    profile = {"skills": ["Python", "Flask"], "education": [], "headline": "Software Engineer"}
    assert _background_line(profile) == "I'm a Software Engineer with a background in Python and Flask."


def test_background_line_handles_a_bare_profile():
    assert _background_line({}) == ""


def test_subject_leads_with_the_role_title_when_there_is_an_opening():
    assert _subject(PROFILE, "Stripe", {"title": "Backend Engineer"}) == "Backend Engineer Opening at Stripe"


def test_subject_falls_back_to_headline_without_an_opening():
    assert _subject(PROFILE, "Stripe", None) == "SWE Opportunities at Stripe"


def test_subject_is_truncated_to_the_length_cap():
    long_title = "Senior Staff Principal Distinguished Backend Infrastructure Platform Engineer"
    subject = _subject(PROFILE, "Stripe", {"title": long_title})
    assert len(subject) <= drafting.SUBJECT_MAX_CHARS


# --- full assembly ------------------------------------------------------------

def test_draft_role_email_assembles_the_fixed_template_around_the_persuasion_line(monkeypatch):
    seen = {}

    def fake_complete_json(system, prompt, schema_cls, **kw):
        seen["system"] = system
        seen["prompt"] = prompt
        return PersuasionLine(text="My auto-apply project used the same Python/Flask stack this role is built on.")

    monkeypatch.setattr(drafting.llm, "complete_json", fake_complete_json)
    profile = {
        "full_name": "Omkar Jahagirdar",
        "headline": "Software Engineer",
        "skills": ["Python", "Flask", "SQL"],
        "education": [{"degree": "MS", "field": "Computer Science", "school": "Stony Brook University"}],
    }
    draft = draft_role_email(profile, {"name": "Stripe", "domain": "stripe.com"}, {"title": "Backend Engineer"})

    assert draft["subject"] == "Backend Engineer Opening at Stripe"
    body = draft["body_template"]
    assert body.startswith("Hi {first_name},\n\n")
    assert "I came across the Backend Engineer opening at Stripe and wanted to reach out directly." in body
    assert "I recently completed my MS in Computer Science at Stony Brook University" in body
    assert "My auto-apply project used the same Python/Flask stack" in body
    assert "I've attached my resume" in body
    assert body.rstrip().endswith("Thanks for your time,\nOmkar")
    assert "PersuasionLine" not in body  # sanity: schema name never leaks into copy


def test_draft_role_email_still_works_with_a_bare_profile_and_no_opening(monkeypatch):
    monkeypatch.setattr(drafting.llm, "complete_json", lambda *a, **kw: PersuasionLine(text="I'd welcome the chance to talk."))
    draft = draft_role_email({"full_name": "Omkar"}, {"name": "Acme"}, None)
    assert draft["subject"] == "New Grad Opportunities at Acme"
    assert draft["body_template"].startswith("Hi {first_name},\n\n")
