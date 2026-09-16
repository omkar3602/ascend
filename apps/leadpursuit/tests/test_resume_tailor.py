from services.llm_schema import ExperienceRewrite, ProjectRewrite, TailoredResumeContent
from services.resume_tailor import apply_tailoring, build_prompt

PROFILE = {
    "summary": "Original summary.",
    "skills": ["Python", "Flask", "SQL", "Go"],
    "experience": [
        {"title": "Intern", "company": "Acme", "bullets": ["Did A", "Did B", "Did C"]},
        {"title": "TA", "company": "Uni", "bullets": ["Taught X"]},
    ],
    "projects": [{"name": "P1", "bullets": ["Built P1"]}],
    "education": [{"school": "Uni"}],
}


def _tailored(**kw):
    base = dict(summary="New summary.", experience_rewrites=[], project_rewrites=[], emphasized_skills=[])
    base.update(kw)
    return TailoredResumeContent(**base)


def test_apply_rewrites_in_place_without_mutating_input():
    t = _tailored(
        experience_rewrites=[ExperienceRewrite(experience_index=0, bullets=["A'", "B'", "C'"])],
        project_rewrites=[ProjectRewrite(project_index=0, bullets=["Built P1 better"])],
        emphasized_skills=["sql", "Flask"],
    )
    out = apply_tailoring(PROFILE, t)
    assert out["summary"] == "New summary."
    assert out["experience"][0]["bullets"] == ["A'", "B'", "C'"]
    assert out["projects"][0]["bullets"] == ["Built P1 better"]
    assert out["skills"] == ["SQL", "Flask", "Python", "Go"]
    assert PROFILE["summary"] == "Original summary."
    assert PROFILE["experience"][0]["bullets"] == ["Did A", "Did B", "Did C"]


def test_out_of_range_index_is_ignored():
    t = _tailored(experience_rewrites=[ExperienceRewrite(experience_index=7, bullets=["x"])])
    out = apply_tailoring(PROFILE, t)
    assert out["experience"] == PROFILE["experience"]


def test_bullet_count_is_pinned_to_original():
    fewer = _tailored(experience_rewrites=[ExperienceRewrite(experience_index=0, bullets=["only one"])])
    assert apply_tailoring(PROFILE, fewer)["experience"][0]["bullets"] == ["only one", "Did B", "Did C"]
    more = _tailored(experience_rewrites=[ExperienceRewrite(experience_index=1, bullets=["a", "b", "c"])])
    assert apply_tailoring(PROFILE, more)["experience"][1]["bullets"] == ["a"]


def test_invented_skills_are_dropped():
    t = _tailored(emphasized_skills=["Kubernetes", "Go"])
    assert apply_tailoring(PROFILE, t)["skills"] == ["Go", "Python", "Flask", "SQL"]


def test_prompt_contains_profile_and_opening():
    prompt = build_prompt(PROFILE, {"title": "Backend Engineer", "description_snippet": "Go services"})
    assert "Backend Engineer" in prompt
    assert "Did A" in prompt
