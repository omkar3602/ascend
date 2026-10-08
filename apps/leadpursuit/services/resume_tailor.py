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

from services import llm, skills as skills_lib
from services.llm_schema import ShortenedResumeContent, TailoredResumeContent

SYSTEM_PROMPT = """You tailor a candidate's resume toward one specific job opening.

Match the posting's own wording wherever it's truthfully already what the candidate did. If the posting says "Kubernetes," "distributed systems," "CI/CD pipelines," or any other specific term, and the candidate's existing skills or bullets already describe that work, use the posting's exact term in the rewrite instead of a looser paraphrase - a resume that echoes the posting's real keywords reads as more relevant and matches ATS keyword scans. This is re-wording the candidate's own true experience, never inventing new experience: only reuse a keyword the resume already supports with real, existing evidence. If the posting mentions something the candidate has no basis for, leave it alone.

Write it naturally. Vary sentence structure and word choice the way a person editing their own resume would. Don't stuff a bullet with keywords back to back, don't repeat the same keyword in three consecutive bullets when once or twice reads naturally, and avoid generic LLM-sounding phrasing ("leveraged," "spearheaded," "passionate about," "cutting-edge," "utilize," "synergy"). It should read like a strong candidate's real resume, not a keyword-stuffed one built to fool a filter.

You may:
- Rewrite the professional summary (2-3 sentences) to lead with what matters most for this role, in the posting's own terms for whatever the candidate genuinely has.
- Rewrite experience and project bullets to foreground the most relevant responsibilities, technologies, and outcomes, matching the posting's terminology wherever it's truthfully already what the candidate did. Keep every bullet truthful to the original: same employer, same scope, same numbers. You may reorder bullets within a role, tighten wording, and lead with impact.
- Choose which of the candidate's EXISTING skills to list first, prioritizing whichever ones the posting calls out.

You may NOT:
- Add any technology, tool, metric, responsibility, or achievement that is not already present somewhere in the original resume - matching the posting's language means re-wording an existing truth, never inventing a new one.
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


def _reorder_by_emphasis(items, emphasized_lower_ordered):
    """Move named items first (in the order the model gave them), never
    trusting a name that isn't already in the list - same "no invented
    skills" guarantee as before, just factored out so both the flat-list
    and grouped-by-category shapes can use it."""
    by_lower = {s.strip().lower(): s for s in items if isinstance(s, str)}
    emphasized = []
    for name in emphasized_lower_ordered:
        match = by_lower.get(name)
        if match and match not in emphasized:
            emphasized.append(match)
    rest = [s for s in items if s not in emphasized]
    return emphasized + rest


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

    emphasized_lower = [(s or "").strip().lower() for s in tailored.emphasized_skills]
    skills = result.get("skills") or []
    if skills_lib.is_grouped(skills):
        # Reorder each category's own items by emphasis; never change which
        # categories exist or their order - that's the resume's layout, not
        # something a tailoring pass should be allowed to touch.
        result["skills"] = [
            {**group, "items": _reorder_by_emphasis(group.get("items") or [], emphasized_lower)}
            for group in skills
        ]
    else:
        result["skills"] = _reorder_by_emphasis([s for s in skills if isinstance(s, str)], emphasized_lower)
    return result


# --- fit-to-one-page by rephrasing ------------------------------------------
#
# When the rendered resume runs long, we used to just shrink the print scale.
# That makes it fit but also makes it small and cramped. Instead, ask the
# model to say the same things in less space - tighter bullets, a shorter
# summary, and (if it's still too long) dropping the least relevant project
# entirely - and re-render at full size. Unlike tailor_resume/apply_tailoring,
# bullet counts are explicitly allowed to shrink here; that's the point.

SHORTEN_SYSTEM_PROMPT = """You make a candidate's resume shorter so it fits on one printed page, without changing what it says is true.

If the resume already uses specific terms from the target opening (a technology, a methodology, exact phrasing the posting itself used), keep those exact terms when you tighten a bullet - trim the surrounding words, not the keyword itself. Losing the posting's language while shortening would undo work a separate tailoring pass already did.

You may:
- Rewrite the professional summary to 1-2 tight sentences.
- Rewrite experience and project bullets to be more concise - fewer words per bullet, and fewer bullets per role if some are redundant or low-impact. Keep the strongest, most specific bullets; cut the weakest.
- If the resume is still too long after tightening bullets, pick the single least relevant project (if there is more than one) to drop entirely.

You may NOT:
- Add any technology, tool, metric, responsibility, or achievement that is not already present somewhere in the original resume.
- Change titles, companies, dates, schools, or degrees.
- Rewrite a role's bullets to more bullets than it already has - only the same number or fewer.
- Drop every project, or the only project, or any experience entry.

Return only the JSON described by the schema. Only include experience_rewrites/project_rewrites for entries you're actually shortening - leave the rest out."""


def build_shorten_prompt(profile, opening=None):
    parts = [
        "Candidate resume (JSON) - this is the CURRENT content, already rendered, but it runs over one page:",
        json.dumps(
            {
                "summary": profile.get("summary"),
                "skills": profile.get("skills"),
                "experience": profile.get("experience"),
                "projects": profile.get("projects"),
                "education": profile.get("education"),
            },
            indent=2,
        ),
    ]
    if opening:
        parts += [
            "",
            "Target opening (JSON) - keep whatever is most relevant to this when deciding what to cut:",
            json.dumps(
                {"title": opening.get("title"), "description": opening.get("description_snippet")}
            ),
        ]
    parts += ["", "Make it shorter so it fits on one page."]
    return "\n".join(parts)


def shorten_resume(profile, opening=None):
    """Returns a ShortenedResumeContent. Raises on API failure."""
    return llm.complete_json(
        SHORTEN_SYSTEM_PROMPT, build_shorten_prompt(profile, opening), ShortenedResumeContent, max_tokens=4000, temperature=0.3
    )


def apply_shortening(profile, shortened):
    """Return a new profile dict with the shortening spliced in. Never
    mutates the input. Unlike apply_tailoring, a rewrite may reduce a role's
    bullet count (that's the point) but never increase it, and a bullet list
    is never emptied outright - a role or project always keeps at least one
    bullet, so shortening can't accidentally erase an entire entry's content."""
    result = copy.deepcopy(profile)
    if shortened.summary and shortened.summary.strip():
        result["summary"] = shortened.summary.strip()

    experience = result.get("experience") or []
    for rewrite in shortened.experience_rewrites:
        idx = rewrite.experience_index
        if 0 <= idx < len(experience):
            original = experience[idx].get("bullets") or []
            tightened = [b.strip() for b in (rewrite.bullets or []) if b and b.strip()]
            if tightened:
                experience[idx]["bullets"] = tightened[: len(original)] if original else tightened

    projects = result.get("projects") or []
    for rewrite in shortened.project_rewrites:
        idx = rewrite.project_index
        if 0 <= idx < len(projects):
            original = projects[idx].get("bullets") or []
            tightened = [b.strip() for b in (rewrite.bullets or []) if b and b.strip()]
            if tightened:
                projects[idx]["bullets"] = tightened[: len(original)] if original else tightened

    # Never drop the only project, and never trust an out-of-range index.
    if len(projects) > 1:
        drop = {i for i in shortened.drop_project_indices if 0 <= i < len(projects)}
        if drop and len(drop) < len(projects):
            result["projects"] = [p for i, p in enumerate(projects) if i not in drop]

    return result
