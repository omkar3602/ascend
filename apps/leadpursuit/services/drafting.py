"""Draft the one email a batch sends about a role.

The model sees the candidate profile, the company, and the chosen opening
(or none). It never sees a recruiter: the same body goes to every selected
contact, and only the greeting line changes per copy. The body therefore
must start with the literal placeholder line `Hi {first_name},` which
instantiate() fills in per recipient.
"""
import json

from services import llm
from services.llm_schema import DraftEmail

GREETING_PLACEHOLDER = "{first_name}"

SYSTEM_PROMPT = """You write one short, specific cold-outreach email from a job seeker to a recruiting team at a company. The same email will be sent to several recruiters there, so it must be about the candidate and the role - never about any individual recruiter.

Hard rules:
- Plain text only. No markdown, no bullet points, no square-bracket placeholders.
- The body's first line must be exactly: Hi {first_name},
  (keep the curly braces; the app fills in each recipient's name). Then a blank line.
- Body is 110-170 words after the greeting: one line on who the candidate is, one or two lines tying their most relevant experience to this company (and to the specific opening if one is given), one clear ask, sign-off with the candidate's first name.
- Use ONLY facts present in the candidate profile. Never invent experience, numbers, schools, or skills.
- If an opening is given: name it once by title, say the candidate has applied or is applying through the official posting, and that a resume tailored to it is attached.
- If no opening is given: say the candidate is interested in roles of the kind described in their notes/headline, ask whether anything is opening up, and mention the attached resume.
- The ask is exactly one of: a 15-minute chat, or passing the resume to the hiring team. Pick whichever fits.
- Do not flatter, do not apologize for reaching out, do not mention that this email was drafted with AI.
- Subject line: under 70 characters, specific, no clickbait. Include the role title if there is an opening, otherwise the candidate's target role and the company name."""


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
    """Kept separate from the API call so prompt assembly is unit-testable."""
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
    parts += ["", "Write the email now."]
    return "\n".join(parts)


def _ensure_placeholder(body):
    """The prompt asks for the placeholder line, but guarantee it: if the
    model wrote a concrete greeting instead, replace that first line."""
    body = body.strip()
    if body.startswith(f"Hi {GREETING_PLACEHOLDER}"):
        return body
    lines = body.split("\n")
    first = lines[0].strip().lower()
    if first.startswith(("hi ", "hello", "hey ", "dear ")) and len(first) < 60:
        lines[0] = f"Hi {GREETING_PLACEHOLDER},"
        return "\n".join(lines)
    return f"Hi {GREETING_PLACEHOLDER},\n\n{body}"


def draft_role_email(profile, company, opening=None):
    """Returns {"subject", "body_template"}. Raises on API failure."""
    draft = llm.complete_json(
        SYSTEM_PROMPT, build_prompt(profile, company, opening), DraftEmail, max_tokens=2000, temperature=0.6
    )
    return {"subject": draft.subject.strip(), "body_template": _ensure_placeholder(draft.body_text)}


def instantiate(body_template, first_name):
    """Fill the greeting for one recipient."""
    name = (first_name or "").strip() or "there"
    return (body_template or "").replace(GREETING_PLACEHOLDER, name)
