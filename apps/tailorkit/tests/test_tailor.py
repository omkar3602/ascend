import copy

from apps.tailorkit.services import tailor
from apps.tailorkit.services.schema import Resume, ShortenResult
from apps.tailorkit.tests.conftest import needs_office, sample_resume


def test_enforce_facts_restores_fixed_fields_and_drops_invented_jobs():
    base = sample_resume()
    model = copy.deepcopy(base)
    model["name"] = "Jane Q. Doe"
    model["education"][0]["degree"] = "PhD"
    model["experience"][0]["title"] = "Senior Staff Engineer"  # reworded title, same company + dates
    model["experience"][1]["dates"] = "2015 – 2024"
    model["experience"].append({"title": "CTO", "company": "Made Up Inc", "dates": "2024", "location": "", "bullets": ["x"]})
    model["experience"][0]["bullets"] = ["A **new** angle on the same work."]

    fixed, notes = tailor.enforce_facts(base, model)
    assert fixed["name"] == "Jane Doe" and fixed["education"] == base["education"]
    assert [j["company"] for j in fixed["experience"]] == ["Acme 0", "Acme 1", "Acme 2", "Acme 3"]
    assert fixed["experience"][0]["title"] == "Engineer 0" and fixed["experience"][0]["bullets"] == ["A **new** angle on the same work."]
    assert fixed["experience"][1]["dates"] == base["experience"][1]["dates"]
    assert any("Made Up Inc" in n for n in notes) and any("real title" in n for n in notes)


def test_revision_prompt_carries_the_current_draft(monkeypatch):
    seen = {}
    monkeypatch.setattr(tailor.llm, "complete_json", lambda system, user, schema, **kw: seen.update(system=system, user=user))
    tailor.tailor(sample_resume(), "JD text", "Put projects first", current={"name": "draft"})
    assert "CURRENT TAILORED DRAFT" in seen["user"] and "Put projects first" in seen["user"]
    assert "one US Letter page" in seen["system"]  # prompts/resume_tailor.md is what's sent


@needs_office
def test_fit_one_page_asks_the_model_to_cut_until_it_fits(monkeypatch, tmp_path):
    long = sample_resume(bullets_per_job=8, projects=4)
    calls = []

    def fake_shorten(resume, jd, instructions, pages, overflow):
        calls.append((pages, overflow))
        cut = copy.deepcopy(resume)
        for job in cut["experience"]:
            job["bullets"] = job["bullets"][:2]
        return ShortenResult(changes=["Trimmed each job to two bullets"], resume=Resume.model_validate(cut))

    monkeypatch.setattr(tailor, "shorten", fake_shorten)
    resume, pages, level, notes = tailor.fit_one_page(long, str(tmp_path), long, "JD", "")
    assert pages == 1 and level == 0 and len(calls) == 1
    assert calls[0][0] > 1 and calls[0][1]  # told how far it ran over
    assert "Trimmed each job to two bullets" in notes


def test_job_with_changed_title_and_dates_is_restored_not_dropped():
    base = sample_resume()
    base["experience"][1]["company"] = "SculptSoft LLC."
    model = copy.deepcopy(base)
    job = model["experience"][1]
    job.update(title="AI/ML Intern (Backend Streaming)", company="SculptSoft", dates="Summer 2025")
    job["bullets"] = ["Rewritten bullet."]

    fixed, notes = tailor.enforce_facts(base, model)
    restored = fixed["experience"][1]
    assert len(fixed["experience"]) == 4
    assert (restored["title"], restored["company"], restored["dates"]) == (
        base["experience"][1]["title"], "SculptSoft LLC.", base["experience"][1]["dates"])
    assert restored["bullets"] == ["Rewritten bullet."]
    assert any("real title" in n for n in notes) and any("real dates" in n for n in notes)
    assert not any("Removed" in n for n in notes)


def test_jobs_keep_the_base_order():
    base = sample_resume()
    model = copy.deepcopy(base)
    model["experience"].reverse()
    fixed, _ = tailor.enforce_facts(base, model)
    assert [j["company"] for j in fixed["experience"]] == [j["company"] for j in base["experience"]]


def test_sections_keep_the_base_order():
    base = sample_resume()
    model = copy.deepcopy(base)
    model["section_order"] = ["skills", "experience", "projects", "education"]  # education moved to the end
    fixed, notes = tailor.enforce_facts(base, model)
    assert fixed["section_order"] == ["education", "skills", "experience", "projects"]
    assert "Kept your sections in their original order" in notes


def test_a_requested_summary_goes_first_and_unchanged_order_adds_no_note():
    base = sample_resume()
    model = copy.deepcopy(base)
    model["summary"] = "Backend engineer focused on Go services."
    fixed, notes = tailor.enforce_facts(base, model)
    assert fixed["section_order"] == ["summary", "education", "skills", "experience", "projects"]
    assert not any("sections" in n for n in notes)
    model["summary"] = ""
    fixed, notes = tailor.enforce_facts(base, model)
    assert fixed["section_order"] == base["section_order"] and not any("sections" in n for n in notes)


def test_with_email_replaces_the_existing_address():
    from apps.tailorkit.services.tailor import with_email
    r = {"contact": [{"text": "555"}, {"text": "old@x.com", "url": "mailto:old@x.com"}, {"text": "linkedin.com/in/j", "url": "https://linkedin.com/in/j"}]}
    out = with_email(r, "new@y.com")
    assert out["contact"] == [{"text": "555"}, {"text": "new@y.com", "url": "mailto:new@y.com"},
                              {"text": "linkedin.com/in/j", "url": "https://linkedin.com/in/j"}]
    assert r["contact"][1]["text"] == "old@x.com"  # input untouched
    assert with_email(r, "") is r


def test_with_email_adds_one_when_the_base_has_none():
    from apps.tailorkit.services.tailor import with_email
    assert with_email({"contact": [{"text": "555"}]}, "a@b.com")["contact"][1]["text"] == "a@b.com"
    assert with_email({"contact": []}, "a@b.com")["contact"] == [{"text": "a@b.com", "url": "mailto:a@b.com"}]
