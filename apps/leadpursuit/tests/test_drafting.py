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
    tone_cfg = drafting.TONES["direct"]
    assert _intro_line("Stripe", {"title": "Backend Engineer"}, tone_cfg) == (
        "I came across the Backend Engineer opening at Stripe and wanted to reach out directly."
    )


def test_intro_line_falls_back_to_general_interest_without_an_opening():
    line = _intro_line("Stripe", None, drafting.TONES["direct"])
    assert "Stripe" in line and "opening" not in line.lower()


def test_intro_line_varies_by_tone():
    formal = _intro_line("Stripe", {"title": "Backend Engineer"}, drafting.TONES["formal"])
    casual = _intro_line("Stripe", {"title": "Backend Engineer"}, drafting.TONES["casual"])
    assert "Backend Engineer" in formal and "Backend Engineer" in casual
    assert formal != casual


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


def test_background_line_flattens_grouped_skills():
    profile = {
        "skills": [
            {"category": "Languages", "items": ["Python", "Java"]},
            {"category": "Frameworks", "items": ["Flask"]},
        ],
        "education": [{"degree": "MS", "field": "CS", "school": "Stony Brook"}],
    }
    line = _background_line(profile)
    assert "Python, Java and Flask" in line


def test_generic_persuasion_flattens_grouped_skills():
    profile = {
        "skills": [
            {"category": "Languages", "items": ["Python", "Java"]},
            {"category": "Frameworks", "items": ["Flask"]},
        ],
    }
    assert drafting._generic_persuasion(profile) == "My experience with Python, Java and Flask could translate well to this role."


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


def test_draft_role_email_uses_a_different_closing_and_signoff_per_tone(monkeypatch):
    monkeypatch.setattr(drafting.llm, "complete_json", lambda *a, **kw: PersuasionLine(text="X."))
    profile = {"full_name": "Omkar Jahagirdar"}
    direct = draft_role_email(profile, COMPANY, None, tone="direct")
    formal = draft_role_email(profile, COMPANY, None, tone="formal")
    casual = draft_role_email(profile, COMPANY, None, tone="casual")
    assert "Thanks for your time,\nOmkar" in direct["body_template"]
    assert "Thank you for your time and consideration,\nOmkar" in formal["body_template"]
    assert "Thanks!\nOmkar" in casual["body_template"]


def test_draft_role_email_falls_back_to_direct_tone_for_an_unknown_value(monkeypatch):
    monkeypatch.setattr(drafting.llm, "complete_json", lambda *a, **kw: PersuasionLine(text="X."))
    draft = draft_role_email({"full_name": "Omkar"}, COMPANY, None, tone="sarcastic")
    assert "Thanks for your time,\nOmkar" in draft["body_template"]


# --- generic persuasion (skip_persuasion / no LLM call) ----------------------

def test_generic_persuasion_uses_the_most_recent_experience_bullet():
    profile = {
        "experience": [{"company": "Acme", "bullets": ["Built a thing that scaled to 1M users."]}],
        "skills": ["Python"],
    }
    line = drafting._generic_persuasion(profile)
    assert line == "At Acme, built a thing that scaled to 1M users."


def test_generic_persuasion_falls_back_to_skills_without_experience():
    line = drafting._generic_persuasion({"skills": ["Python", "Flask", "SQL"]})
    assert line == "My experience with Python, Flask and SQL could translate well to this role."


def test_generic_persuasion_falls_back_to_a_plain_line_for_a_bare_profile():
    assert drafting._generic_persuasion({}) == "I'd welcome the chance to share more about how my experience could apply here."


def test_draft_role_email_with_use_generic_persuasion_never_calls_the_model(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("should not call the LLM when use_generic_persuasion is set")

    monkeypatch.setattr(drafting.llm, "complete_json", boom)
    profile = {"full_name": "Omkar", "experience": [{"company": "Acme", "bullets": ["Shipped X."]}]}
    draft = draft_role_email(profile, COMPANY, {"title": "Backend Engineer"}, use_generic_persuasion=True)
    assert "At Acme, shipped X." in draft["body_template"]


def test_draft_without_a_resume_does_not_claim_an_attachment():
    for tone in drafting.TONES:
        body = draft_role_email(PROFILE, COMPANY, None, tone=tone, use_generic_persuasion=True, with_resume=False)["body_template"]
        assert "attached" not in body.lower()
        assert drafting.TONES[tone]["closing_no_resume"] in body
