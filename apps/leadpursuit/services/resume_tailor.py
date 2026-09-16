"""Tailor the structured resume to one opening - without letting the model
change any fact.

The response schema (TailoredResumeContent) only has room for a rewritten
summary, rewritten bullets keyed by index, and a re-ordering of *existing*
skills. apply_tailoring() then enforces that on the way in: out-of-range
indexes are ignored, bullet counts are pinned to the original, and any
"emphasized skill" that isn't already on the profile is dropped.
"""
import copy
import json

from services import llm
from services.llm_schema import TailoredResumeContent

SYSTEM_PROMPT = """You tailor a candidate's resume toward one specific job opening.

You may:
- Rewrite the professional summary (2-3 sentences) to lead with what matters most for this role.
- Rewrite experience and project bullets to foreground the most relevant responsibilities, technologies, and outcomes. Keep every bullet truthful to the original: same employer, same scope, same numbers. You may reorder bullets within a role, tighten wording, and lead with impact.
- Choose which of the candidate's EXISTING skills to list first.

You may NOT:
- Add any technology, tool, metric, responsibility, or achievement that is not already present somewhere in the original resume.
- Change titles, companies, dates, schools, or degrees.
- Change the number of bullets in a role.
- Use the job posting's language to claim experience the candidate doesn't have.

Return only the JSON described by the schema."""


def build_prompt(profile, opening):
    return "\n".join(
        [
            "Candidate resume (JSON):",
            json.dumps(
                {
                    "headline": profile.get("headline"),
                    "summary": profile.get("summary"),
                    "skills": profile.get("skills"),
                    "experience": profile.get("experience"),
                    "projects": profile.get("projects"),
                    "education": profile.get("education"),
                },
                indent=2,
            ),
            "",
            "Target opening (JSON):",
            json.dumps(
                {
                    "title": opening.get("title"),
                    "location": opening.get("location"),
                    "summary": opening.get("description_snippet"),
                    "url": opening.get("url"),
                },
                indent=2,
            ),
            "",
            "Tailor the resume for this opening.",
        ]
    )


def tailor_resume(profile, opening):
    """Returns a TailoredResumeContent. Raises on API failure."""
    return llm.complete_json(SYSTEM_PROMPT, build_prompt(profile, opening), TailoredResumeContent, max_tokens=6000, temperature=0.3)


def _pin_bullet_count(original, rewritten):
    original = list(original or [])
    rewritten = [b.strip() for b in (rewritten or []) if b and b.strip()]
    if not rewritten:
        return original
    if len(rewritten) < len(original):
        return rewritten + original[len(rewritten):]
    return rewritten[: len(original)] if original else rewritten


def apply_tailoring(profile, tailored):
    """Return a new profile dict with the tailoring spliced in. Never mutates
    the input, never trusts an index or a skill the model made up."""
    result = copy.deepcopy(profile)
    if tailored.summary and tailored.summary.strip():
        result["summary"] = tailored.summary.strip()

    experience = result.get("experience") or []
    for rewrite in tailored.experience_rewrites:
        idx = rewrite.experience_index
        if 0 <= idx < len(experience):
            experience[idx]["bullets"] = _pin_bullet_count(
                experience[idx].get("bullets"), rewrite.bullets
            )

    projects = result.get("projects") or []
    for rewrite in tailored.project_rewrites:
        idx = rewrite.project_index
        if 0 <= idx < len(projects):
            projects[idx]["bullets"] = _pin_bullet_count(
                projects[idx].get("bullets"), rewrite.bullets
            )

    original_skills = [s for s in (result.get("skills") or []) if isinstance(s, str)]
    by_lower = {s.strip().lower(): s for s in original_skills}
    emphasized = []
    for skill in tailored.emphasized_skills:
        match = by_lower.get((skill or "").strip().lower())
        if match and match not in emphasized:
            emphasized.append(match)
    rest = [s for s in original_skills if s not in emphasized]
    result["skills"] = emphasized + rest
    return result
