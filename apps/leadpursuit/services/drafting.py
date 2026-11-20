"""Draft the one email a batch sends about a role.

The email follows a fixed template - subject, opening line, background line,
closing, and sign-off are all assembled here in Python, word for word the
same shape every time (per tone - see TONES). The one thing that has to
change per role is the paragraph that actually persuades: naming a specific
project or skill and tying it to this opening. That's the only piece an LLM
call generates, and even that can be skipped (use_generic_persuasion) for a
cheaper, faster, less-specific line built straight from the profile.

The model never sees a recruiter: the same body goes to every selected
contact, and only the greeting line changes per copy. The body therefore
starts with the literal placeholder line `Hi {first_name},` which
instantiate() fills in per recipient.
"""
import json

from services import llm
from services import skills as skills_lib
from services.llm_schema import PersuasionLine

GREETING_PLACEHOLDER = "{first_name}"

SUBJECT_MAX_CHARS = 70

DEFAULT_TONE = "direct"

# Everything but the persuasion line is fixed text, per tone. A tone change
# only affects wording here and the style instruction handed to the
# persuasion-line prompt - it never touches what's true (that's all in
# _background_line and the profile facts).
TONES = {
    "direct": {
        "label": "Simple & direct",
        "intro_with_opening": "I came across the {title} opening at {company} and wanted to reach out directly.",
        "intro_general": "I wanted to reach out directly about opportunities at {company}.",
        "closing": "I've attached my resume and would welcome the chance to discuss how I could contribute to the team. Happy to jump on a quick call at your convenience.",
        "closing_no_resume": "I'd welcome the chance to discuss how I could contribute to the team, and I'm happy to send my resume. Happy to jump on a quick call at your convenience.",
        "signoff_lead": "Thanks for your time,",
        "persuasion_style": "Short sentences, plain everyday words, no corporate filler.",
    },
    "formal": {
        "label": "Formal",
        "intro_with_opening": "I am writing to express my interest in the {title} position at {company}.",
        "intro_general": "I am writing to inquire about potential opportunities at {company}.",
        "closing": "Please find my resume attached for your consideration. I would welcome the opportunity to discuss my qualifications at a time that suits you.",
        "closing_no_resume": "I would be glad to share my resume and would welcome the opportunity to discuss my qualifications at a time that suits you.",
        "signoff_lead": "Thank you for your time and consideration,",
        "persuasion_style": "A professional, formal register - complete sentences, no contractions.",
    },
    "casual": {
        "label": "Casual",
        "intro_with_opening": "Saw the {title} opening at {company} and wanted to say hi.",
        "intro_general": "Wanted to reach out about opportunities at {company}.",
        "closing": "Resume's attached - happy to chat whenever works for you.",
        "closing_no_resume": "Happy to send my resume or chat whenever works for you.",
        "signoff_lead": "Thanks!",
        "persuasion_style": "Relaxed and conversational, like a quick note to someone you'd like to work with.",
    },
}

PERSUASION_SYSTEM_PROMPT = """You write exactly one or two sentences that get inserted into a fixed cold-outreach email, in place of this instruction: "one or two sentences on why the candidate's experience fits this specific role."

This is the only part of the email that changes per role, and it's the part that actually persuades - so be concrete. Name ONE specific project, skill, or piece of experience from the candidate's profile (by name - the project's name, the technology, the outcome) and tie it directly to what this role or company needs. Never write a generic line like "I have relevant experience" or "my background aligns well with this role" - those are exactly the throwaway lines this exists to replace.

Tone: {tone_style}

Rules:
- Plain text, one or two sentences, no line breaks, no markdown, no greeting or sign-off.
- Use ONLY facts already in the candidate's profile. Never invent a project, number, technology, or outcome.
- If an opening is given, connect the named project/skill to something about it (its stack, domain, or a stated requirement).
- If no opening is given, connect the named project/skill to the kind of role in the candidate's headline or notes instead.
- Do not restate the candidate's degree, school, or general background - the email already covers that elsewhere."""


def _profile_block(profile):
    return json.dumps(
        {
            "full_name": profile.get("full_name"),
            "headline": profile.get("headline"),
            "summary": profile.get("summary"),
            "skills": profile.get("skills"),
            "experience": [
                {
                    "title": e.get("title"),
                    "company": e.get("company"),
                    "start": e.get("start"),
                    "end": e.get("end"),
                    "bullets": (e.get("bullets") or [])[:4],
                }
                for e in (profile.get("experience") or [])[:4]
            ],
            "education": profile.get("education"),
            "projects": [
                {"name": p.get("name"), "description": p.get("description")}
                for p in (profile.get("projects") or [])[:3]
            ],
            "outreach_notes": profile.get("outreach_notes"),
        },
        indent=2,
    )


def build_prompt(profile, company, opening=None):
    """Prompt for the one LLM-generated piece: the persuasion line. Kept
    separate from the API call so prompt assembly is unit-testable."""
    parts = [
        "Candidate profile (JSON):",
        _profile_block(profile),
        "",
        "Company:",
        json.dumps({"name": company.get("name"), "domain": company.get("domain")}),
        "",
    ]
    if opening:
        parts += [
            "Opening the candidate is pursuing:",
            json.dumps(
                {
                    "title": opening.get("title"),
                    "location": opening.get("location"),
                    "url": opening.get("url"),
                    "summary": opening.get("description_snippet"),
                }
            ),
        ]
    else:
        parts.append("Opening: none - write general interest outreach.")
    parts += ["", "Write the persuasion line now."]
    return "\n".join(parts)


def _first_name(full_name):
    return (full_name or "").strip().split(" ")[0] or None


def _join_natural(items):
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _background_line(profile):
    """The one factual sentence about who the candidate is - built from
    whatever the profile actually has, not asked of the model, so it never
    drifts from what's true."""
    skills_phrase = _join_natural(skills_lib.flatten(profile.get("skills"))[:3])
    education = profile.get("education") or []
    edu = education[0] if education else None
    if edu and (edu.get("school") or edu.get("degree")):
        degree_field = " ".join(p for p in [edu.get("degree"), f"in {edu['field']}" if edu.get("field") else None] if p)
        if degree_field and edu.get("school"):
            base = f"I recently completed my {degree_field} at {edu['school']}"
        elif edu.get("school"):
            base = f"I studied at {edu['school']}"
        else:
            base = f"I recently completed my {degree_field}"
        return f"{base}, with a background in {skills_phrase}." if skills_phrase else f"{base}."
    headline = (profile.get("headline") or "").strip()
    if headline and skills_phrase:
        return f"I'm a {headline} with a background in {skills_phrase}."
    if headline:
        return f"I'm a {headline}."
    if skills_phrase:
        return f"My background is in {skills_phrase}."
    return ""


def _tone_config(tone):
    return TONES.get(tone) or TONES[DEFAULT_TONE]


def _intro_line(company_name, opening, tone_cfg):
    if opening and opening.get("title"):
        return tone_cfg["intro_with_opening"].format(title=opening["title"], company=company_name)
    return tone_cfg["intro_general"].format(company=company_name)


def _subject(profile, company_name, opening):
    if opening and opening.get("title"):
        subject = f"{opening['title']} Opening at {company_name}"
    else:
        target = (profile.get("headline") or "").strip() or "New Grad"
        subject = f"{target} Opportunities at {company_name}"
    return subject[:SUBJECT_MAX_CHARS]


def _persuasion_line(profile, company, opening, tone_cfg):
    system_prompt = PERSUASION_SYSTEM_PROMPT.format(tone_style=tone_cfg["persuasion_style"])
    result = llm.complete_json(
        system_prompt, build_prompt(profile, company, opening), PersuasionLine, max_tokens=400, temperature=0.6
    )
    return " ".join(result.text.split())  # collapse any stray line breaks the model added anyway


def _generic_persuasion(profile):
    """No LLM call: reuse a real fact from the profile instead of a tailored
    line. Less specific to the role, but still true and still concrete -
    for skip_persuasion, where the point is speed/cost over precision."""
    experience = profile.get("experience") or []
    recent = next((e for e in experience if e.get("bullets")), None)
    if recent:
        bullet = recent["bullets"][0].strip()
        bullet = bullet[:1].lower() + bullet[1:] if bullet else bullet
        company = recent.get("company")
        return f"At {company}, {bullet}" if company else bullet.capitalize()
    skills_phrase = _join_natural(skills_lib.flatten(profile.get("skills"))[:3])
    if skills_phrase:
        return f"My experience with {skills_phrase} could translate well to this role."
    return "I'd welcome the chance to share more about how my experience could apply here."


def draft_role_email(profile, company, opening=None, tone=DEFAULT_TONE, use_generic_persuasion=False, with_resume=True):
    """Returns {"subject", "body_template"}. Raises on API failure (unless
    use_generic_persuasion is set, in which case there's no API call to
    fail). with_resume=False swaps the closing for one that doesn't claim an
    attachment."""
    tone_cfg = _tone_config(tone)
    company_name = company.get("name") or "your company"
    persuasion = _generic_persuasion(profile) if use_generic_persuasion else _persuasion_line(profile, company, opening, tone_cfg)
    sender_name = _first_name(profile.get("full_name")) or profile.get("full_name") or ""

    body = "\n\n".join(
        part
        for part in [
            f"Hi {GREETING_PLACEHOLDER},",
            " ".join(p for p in [_intro_line(company_name, opening, tone_cfg), _background_line(profile)] if p),
            persuasion,
            tone_cfg["closing"] if with_resume else tone_cfg["closing_no_resume"],
            f"{tone_cfg['signoff_lead']}\n{sender_name}",
        ]
        if part
    )
    return {"subject": _subject(profile, company_name, opening), "body_template": body}


def instantiate(body_template, first_name):
    """Fill the greeting for one recipient."""
    name = (first_name or "").strip() or "there"
    return (body_template or "").replace(GREETING_PLACEHOLDER, name)
