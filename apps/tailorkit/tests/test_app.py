import time

import pytest

from services import jobs, library, tailor
from services.schema import TailorResult, Resume
from tests.conftest import needs_latex, sample_resume


@pytest.fixture
def client():
    from app import app

    app.config["TESTING"] = True
    return app.test_client()


def test_pages_render(client, library_pdf):
    for url in ("/", "/library"):
        resp = client.get(url)
        assert resp.status_code == 200, url
    assert "Backend Engineer" in client.get("/").get_data(as_text=True)


def test_create_job_validates_inputs(client, library_pdf):
    resp = client.post("/jobs", data={"base": "Backend_Engineer", "job_description": "too short"})
    assert resp.status_code == 400 and "Paste the job description" in resp.get_data(as_text=True)
    resp = client.post("/jobs", data={"base": "Nope", "job_description": "x" * 100})
    assert resp.status_code == 400 and "Pick a base resume" in resp.get_data(as_text=True)


def _wait(job_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        job = jobs.load(job_id)
        if job["status"] in (jobs.DONE, jobs.FAILED):
            return job
        time.sleep(0.2)
    raise AssertionError("job never finished")


@needs_latex
def test_full_run_and_revision(client, library_pdf, monkeypatch):
    monkeypatch.setattr(tailor, "extract_resume", lambda path: sample_resume())
    seen = []

    def fake_tailor(base, jd, instructions, current=None):
        seen.append((instructions, current is not None))
        resume = sample_resume()
        resume["projects"] = resume["projects"][:1]
        return TailorResult(company="Globex", role="Backend Engineer", changes=["Led with Go"], resume=Resume.model_validate(resume))

    monkeypatch.setattr(tailor, "tailor", fake_tailor)
    resp = client.post("/jobs", data={"base": "Backend_Engineer", "job_description": "We need a Go engineer. " * 5, "instructions": "Lead with Go"})
    job_id = resp.headers["Location"].rsplit("/", 1)[-1]
    job = _wait(job_id)
    assert job["status"] == "done", job["error"]
    assert job["company"] == "Globex" and job["pages"] == 1 and job["candidate"] == "Jane Doe"
    pdf = client.get(f"/jobs/{job_id}/resume.pdf?download=1")
    assert pdf.status_code == 200 and "Jane_Doe_Globex.pdf" in pdf.headers["Content-Disposition"]
    assert client.get(f"/jobs/{job_id}/resume.tex").status_code == 200
    assert library.get("Backend_Engineer").is_read  # cached for next time

    resp = client.post(f"/jobs/{job_id}/revise", data={"instructions": "Projects first"})
    child = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert child["status"] == "done" and child["parent_id"] == job_id
    assert seen == [("Lead with Go", False), ("Projects first", True)]

    client.post(f"/jobs/{job_id}/delete")
    assert jobs.load(job_id) is None


def test_failed_job_shows_the_error(client, library_pdf, monkeypatch):
    def boom(path):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(tailor, "extract_resume", boom)
    resp = client.post("/jobs", data={"base": "Backend_Engineer", "job_description": "A job description long enough to pass. " * 3})
    job = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert job["status"] == "failed" and "model unavailable" in job["error"]
    assert "model unavailable" in client.get(f"/jobs/{job['id']}").get_data(as_text=True)


def test_job_ids_cannot_escape_the_outputs_folder(client):
    assert client.get("/jobs/..%2F..%2Fetc").status_code == 404
    assert jobs.load("../x") is None
