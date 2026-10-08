"""The candidate's skills list can be stored two ways:

- flat: ["Python", "Flask", "SQL"] - the original, simple shape.
- grouped: [{"category": "Languages", "items": ["Python", "Java"]}, ...] -
  for a resume that lists skills by category (the format
  templates/resume/resume.html renders when the shape is grouped).

Anything that just wants "the candidate's skills" as a flat list of strings
(tailoring's emphasis reordering, drafting's background/persuasion lines)
goes through flatten() here rather than assuming either shape itself.
"""


def is_grouped(skills):
    return bool(skills) and isinstance(skills[0], dict)


def flatten(skills):
    """Always returns a flat list of skill strings, regardless of shape."""
    if is_grouped(skills):
        out = []
        for group in skills:
            out.extend(s for s in (group.get("items") or []) if isinstance(s, str))
        return out
    return [s for s in (skills or []) if isinstance(s, str)]
