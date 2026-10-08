from services.llm_schema import (
    ExperienceRewrite,
    ProjectRewrite,
    ShortenedExperienceRewrite,
    ShortenedProjectRewrite,
    ShortenedResumeContent,
    TailoredResumeContent,
)
from services.resume_tailor import apply_shortening, apply_tailoring, build_prompt, build_shorten_prompt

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


# --- grouped (categorized) skills --------------------------------------------

GROUPED_PROFILE = dict(
    PROFILE,
    skills=[
        {"category": "Languages", "items": ["Python", "Java", "SQL"]},
        {"category": "Frameworks", "items": ["Flask", "Django"]},
    ],
)


def test_emphasis_reorders_items_within_their_own_category_only():
    t = _tailored(emphasized_skills=["sql", "django"])
    out = apply_tailoring(GROUPED_PROFILE, t)
    assert out["skills"] == [
        {"category": "Languages", "items": ["SQL", "Python", "Java"]},
        {"category": "Frameworks", "items": ["Django", "Flask"]},
    ]


def test_grouped_skills_keep_their_categories_and_order_even_with_no_emphasis():
    t = _tailored(emphasized_skills=[])
    out = apply_tailoring(GROUPED_PROFILE, t)
    assert [g["category"] for g in out["skills"]] == ["Languages", "Frameworks"]
    assert out["skills"][0]["items"] == ["Python", "Java", "SQL"]


def test_grouped_skills_ignore_an_invented_emphasis_name():
    t = _tailored(emphasized_skills=["Kubernetes"])
    out = apply_tailoring(GROUPED_PROFILE, t)
    assert out["skills"] == GROUPED_PROFILE["skills"]


def test_grouped_skills_input_is_not_mutated():
    t = _tailored(emphasized_skills=["sql"])
    apply_tailoring(GROUPED_PROFILE, t)
    assert GROUPED_PROFILE["skills"][0]["items"] == ["Python", "Java", "SQL"]


# --- shortening (fit-to-one-page by rephrasing) -----------------------------

def _shortened(**kw):
    base = dict(summary="Shorter.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[])
    base.update(kw)
    return ShortenedResumeContent(**base)


def test_shortening_can_reduce_bullet_count_unlike_tailoring():
    t = _shortened(experience_rewrites=[ShortenedExperienceRewrite(experience_index=0, bullets=["Tighter A"])])
    out = apply_shortening(PROFILE, t)
    assert out["experience"][0]["bullets"] == ["Tighter A"]  # 3 -> 1, not padded back out
    assert PROFILE["experience"][0]["bullets"] == ["Did A", "Did B", "Did C"]  # input untouched


def test_shortening_never_increases_bullet_count_beyond_the_original():
    t = _shortened(experience_rewrites=[ShortenedExperienceRewrite(experience_index=1, bullets=["a", "b", "c"])])
    out = apply_shortening(PROFILE, t)
    assert out["experience"][1]["bullets"] == ["a"]  # role only ever had 1 bullet


def test_shortening_applies_project_rewrites_too():
    t = _shortened(project_rewrites=[ShortenedProjectRewrite(project_index=0, bullets=["Tighter P1"])])
    assert apply_shortening(PROFILE, t)["projects"][0]["bullets"] == ["Tighter P1"]


def test_shortening_drops_the_named_project_when_more_than_one_exists():
    profile = dict(PROFILE, projects=[{"name": "P1", "bullets": ["a"]}, {"name": "P2", "bullets": ["b"]}])
    t = _shortened(drop_project_indices=[1])
    out = apply_shortening(profile, t)
    assert [p["name"] for p in out["projects"]] == ["P1"]


def test_shortening_never_drops_the_only_project():
    t = _shortened(drop_project_indices=[0])  # PROFILE has exactly one project
    out = apply_shortening(PROFILE, t)
    assert len(out["projects"]) == 1


def test_shortening_ignores_out_of_range_drop_index():
    profile = dict(PROFILE, projects=[{"name": "P1", "bullets": ["a"]}, {"name": "P2", "bullets": ["b"]}])
    t = _shortened(drop_project_indices=[99])
    out = apply_shortening(profile, t)
    assert len(out["projects"]) == 2


def test_shorten_prompt_contains_current_content_and_opening():
    prompt = build_shorten_prompt(PROFILE, {"title": "Backend Engineer", "description_snippet": "Go services"})
    assert "Backend Engineer" in prompt
    assert "Did A" in prompt


def test_shorten_prompt_works_without_an_opening():
    prompt = build_shorten_prompt(PROFILE)
    assert "Did A" in prompt
