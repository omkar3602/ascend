import copy

from services import tailor
from services.schema import Resume, ShortenResult
from tests.conftest import needs_latex, sample_resume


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
    assert "one US Letter page" in seen["system"]  # prompts/tailor.md is what's sent


@needs_latex
def test_fit_one_page_asks_the_model_to_cut_until_it_fits(monkeypatch, tmp_path):
    long = sample_resume(bullets_per_job=6, projects=3)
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
