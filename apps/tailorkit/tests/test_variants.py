"""The Resume tab's "Start from" dropdown (#177): the base resume or a variant."""
import os
import re

import pytest

from apps.tailorkit.services import jobs, library, tailor
from apps.tailorkit.services.schema import Resume, TailorResult
from apps.tailorkit.tests.conftest import sample_resume
from apps.tailorkit.tests.test_app import _wait, client, tailorkit_app  # noqa: F401 - fixtures

JD = "We need a data engineer. " * 5


def _resume_for(path):
    """A different project on each resume, so a mix-up shows."""
    resume = sample_resume(projects=1)
    resume["projects"][0]["name"] = {"Jane_Doe_Data_Engineer.pdf": "Warehouse", "Jane_Doe_ML_AI_Engineer.pdf": "Forecaster"}.get(
        os.path.basename(path), "Website")
    return resume


@pytest.fixture
def read(variant_pdfs, monkeypatch):
    monkeypatch.setattr(tailor, "extract_resume", _resume_for)
    for entry in library.choices():
        library.structured(entry)


def _fieldsets(html):
    return dict(re.findall(r'<fieldset class="field projects" data-resume="(\w*)"([^>]*)>', html))


def test_the_dropdown_lists_the_variants_that_have_a_pdf(client, variant_pdfs):  # noqa: F811
    assert [(e.key, e.label) for e in library.choices()] == [("", "Default"), ("data", "Data Engineer"), ("ml", "ML/AI")]
    html = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert '<option value="" selected>Default (base resume)</option>' in html
    assert '<option value="data" >Data Engineer</option>' in html and '<option value="ml" >ML/AI</option>' in html
    assert 'value="backend"' not in html
    assert _fieldsets(html) == {"": "", "data": " hidden disabled", "ml": " hidden disabled"}


def test_each_resume_keeps_its_own_projects_and_cache(client, read):  # noqa: F811
    assert [library.project_names(e) for e in library.choices()] == [["Website"], ["Warehouse"], ["Forecaster"]]
    html = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert all(f'value="{name}" checked' in html for name in ("Website", "Warehouse", "Forecaster"))


def test_a_run_and_its_revision_start_from_the_picked_resume(client, read, monkeypatch):  # noqa: F811
    seen = []

    def fake_tailor(base, jd, instructions, current=None):
        seen.append([p["name"] for p in base["projects"]])
        return TailorResult(company="Globex", role="Data Engineer", resume=Resume.model_validate(base))

    monkeypatch.setattr(tailor, "tailor", fake_tailor)
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": JD, "base": "data", "projects_shown": "1", "projects": ["Warehouse"]})
    job = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert job["status"] == "done", job["error"]
    assert (job["base"], job["base_label"]) == ("data", "Data Engineer")
    assert "From <strong>Data Engineer</strong>" in client.get(f"/tailorkit/resume/jobs/{job['id']}").get_data(as_text=True)
    resp = client.post(f"/tailorkit/resume/jobs/{job['id']}/revise", data={"instructions": "Shorter"})
    child = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert child["status"] == "done" and child["base_label"] == "Data Engineer" and seen == [["Warehouse"], ["Warehouse"]]
    # Start over from these inputs: the same resume is picked again
    html = client.get(f"/tailorkit/resume/?from={job['id']}").get_data(as_text=True)
    assert '<option value="data" selected>' in html and _fieldsets(html)["data"] == ""


def test_a_wrong_pick_is_refused_and_keeps_what_you_typed(client, read):  # noqa: F811
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": JD, "base": "data", "projects_shown": "1", "projects": ["Website"]})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400 and "on your Data Engineer resume" in html and '<option value="data" selected>' in html and JD.strip() in html
    for key in ("backend", "../base_resume"):
        resp = client.post("/tailorkit/resume/jobs", data={"job_description": JD, "base": key})
        assert resp.status_code == 400 and "pick another one" in resp.get_data(as_text=True)


def test_a_variant_removed_before_its_run_fails_with_the_reason(client, read, variant_pdfs):  # noqa: F811
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": JD, "base": "ml"})
    os.remove(os.path.join(variant_pdfs, "Jane_Doe_ML_AI_Engineer.pdf"))
    job = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert job["status"] == jobs.FAILED and "ML/AI resume" in job["error"]


def test_manage_lists_every_resume_and_opens_each_pdf(client, variant_pdfs):  # noqa: F811
    html = client.get("/tailorkit/resume/library").get_data(as_text=True)
    assert "/tailorkit/resume/library/original.pdf?resume=data" in html and "ML/AI" in html
    assert client.get("/tailorkit/resume/library/original.pdf?resume=data").status_code == 200
    assert client.get("/tailorkit/resume/library/original.pdf").status_code == 200
    assert client.get("/tailorkit/resume/library/original.pdf?resume=backend").status_code == 404


def test_the_software_engineer_pdf_is_found_by_its_name(variant_pdfs):
    ml = os.path.join(variant_pdfs, "Jane_Doe_ML_AI_Engineer.pdf")
    os.rename(ml, os.path.join(variant_pdfs, "Jane_Doe_Software_Engineer.pdf"))
    assert [(e.key, e.label) for e in library.choices()] == [("", "Default"), ("backend", "Software Engineer"), ("data", "Data Engineer")]
    # its name before #183
    os.rename(os.path.join(variant_pdfs, "Jane_Doe_Software_Engineer.pdf"), os.path.join(variant_pdfs, "Jane_Doe_Backend_Engineer.pdf"))
    assert [e.key for e in library.choices()] == ["", "data"]


@pytest.mark.parametrize("base, saved, shown", [
    (None, "Software Engineer", "Default"), ("", "Software Engineer", "Default"),   # the base resume, under its old name
    ("backend", "Backend", "Software Engineer"), ("backend", "Software Engineer", "Software Engineer"),
    (None, "Data Analyst", "Data Analyst"),   # a resume from before the variants keeps its name
])
def test_runs_made_before_the_rename_show_the_new_names(tailorkit_app, base, saved, shown):  # noqa: F811
    from core.db import db
    from core.models import ResumeVersion

    run_id = "20261201-090000-aaaa"
    os.makedirs(os.path.dirname(jobs.path(run_id, "job.json")))
    job = {"id": run_id, "created_at": "2026-12-01T09:00:00", "status": jobs.DONE, "base": base, "base_label": saved}
    with tailorkit_app.app_context():
        try:
            jobs._save(job)
            jobs.record(job)
            assert ResumeVersion.query.filter_by(run_id=run_id).one().base_label == saved
            assert jobs.load(run_id)["base_label"] == shown
            jobs.requeue_interrupted()   # the worker's start puts the company page's copy right
            db.session.expire_all()
            assert ResumeVersion.query.filter_by(run_id=run_id).one().base_label == shown
        finally:
            jobs.delete(run_id)
