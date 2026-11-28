import json
import os
import re
import shutil
import time

import pytest

from apps.tailorkit.services import jobs, library, tailor
from apps.tailorkit.services.schema import TailorResult, Resume
from apps.tailorkit.tests.conftest import needs_office, sample_resume


_APP = []


@pytest.fixture(scope="module")
def tailorkit_app(tmp_path_factory):
    # Built once, as the old module-level app was.
    from app import create_app
    from core.db import db
    from tests.dbutil import fresh_url

    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path_factory.mktemp("tailorkit"))},
                     background=False, apps=["tailorkit"])
    with app.app_context():
        db.create_all()   # resume_versions (Phase 3)
    _APP[:] = [app]
    return app


@pytest.fixture
def client(tailorkit_app):
    return tailorkit_app.test_client()


def test_pages_render(client, library_pdf):
    for url in ("/tailorkit/resume/", "/tailorkit/resume/library"):
        resp = client.get(url)
        assert resp.status_code == 200, url
    page = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert "Software Engineer" in page and 'name="base"' not in page


def test_create_job_validates_inputs(client, library_pdf):
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "too short"})
    assert resp.status_code == 400 and "Paste the job description" in resp.get_data(as_text=True)
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "x" * 100, "email": "someone@else.com"})
    assert resp.status_code == 400 and "Pick one of your emails" in resp.get_data(as_text=True)


def test_email_dropdown_lists_configured_addresses(client, library_pdf, monkeypatch):
    monkeypatch.setattr("apps.tailorkit.config.RESUME_EMAILS", [])
    assert "Email on resume" not in client.get("/tailorkit/resume/").get_data(as_text=True)
    monkeypatch.setattr("apps.tailorkit.config.RESUME_EMAILS", ["jane@work.dev", "jane@school.edu"])
    page = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert '<option value="jane@work.dev" selected>' in page and "jane@school.edu" in page


def _docx_text(path):
    from docx import Document

    return "\n".join(p.text for p in Document(path).paragraphs)


def _wait(job_id):
    """Run the queue as the worker would (Phase 4: the website only queues runs)."""

    app = _APP[0]
    with app.app_context():
        while jobs.run_next():
            pass
    job = jobs.load(job_id)
    assert job["status"] in (jobs.DONE, jobs.FAILED), job["status"]
    return job


@needs_office
def test_full_run_and_revision(client, library_pdf, monkeypatch):
    monkeypatch.setattr(tailor, "extract_resume", lambda path: sample_resume())
    seen = []

    def fake_tailor(base, jd, instructions, current=None):
        seen.append((instructions.split("\n\n")[0], current is not None))
        resume = sample_resume()
        resume["projects"] = resume["projects"][:1]
        return TailorResult(company="Globex", role="Backend Engineer", changes=["Led with Go"], resume=Resume.model_validate(resume))

    monkeypatch.setattr(tailor, "tailor", fake_tailor)
    monkeypatch.setattr("apps.tailorkit.config.RESUME_EMAILS", ["jane@work.dev", "jane@school.edu"])
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "We need a Go engineer. " * 5,
                                      "instructions": "Lead with Go", "email": "jane@school.edu"})
    job_id = resp.headers["Location"].rsplit("/", 1)[-1]
    job = _wait(job_id)
    assert job["status"] == "done", job["error"]
    assert job["company"] == "Globex" and job["pages"] == 1 and job["candidate"] == "Jane Doe"
    docx = _docx_text(jobs.path(job_id, "resume.docx"))
    assert "jane@school.edu" in docx and "jane@example.com" not in docx
    pdf = client.get(f"/tailorkit/resume/jobs/{job_id}/resume.pdf?download=1")
    assert pdf.status_code == 200 and "Jane_Doe_Globex.pdf" in pdf.headers["Content-Disposition"]
    raw = client.get(f"/tailorkit/resume/jobs/{job_id}/resume.docx")
    assert raw.status_code == 200 and "Jane_Doe_Globex.docx" in raw.headers["Content-Disposition"]
    assert library.current().is_read  # cached for next time

    resp = client.post(f"/tailorkit/resume/jobs/{job_id}/revise", data={"instructions": "Projects first"})
    child = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert child["status"] == "done" and child["parent_id"] == job_id
    assert child["email"] == "jane@school.edu" and "jane@school.edu" in _docx_text(jobs.path(child["id"], "resume.docx"))
    assert seen == [("Lead with Go", False), ("Projects first", True)]

    from core.models import ResumeVersion
    with client.application.app_context():   # Phase 3: each run has a row, linked to its company
        row = ResumeVersion.query.filter_by(run_id=job_id).one()
        assert row.status == "done" and row.role == "Backend Engineer" and row.finished_at
        assert row.company.name == "Globex" and not row.company.on_leads_board
        assert ResumeVersion.query.filter_by(run_id=child["id"]).one().parent_run_id == job_id

    client.post(f"/tailorkit/resume/jobs/{job_id}/delete")
    assert jobs.load(job_id) is None
    with client.application.app_context():
        assert ResumeVersion.query.filter_by(run_id=job_id).count() == 0


def test_failed_job_shows_the_error(client, library_pdf, monkeypatch):
    def boom(path):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(tailor, "extract_resume", boom)
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "A job description long enough to pass. " * 3})
    job = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert job["status"] == "failed" and "model unavailable" in job["error"]
    assert "model unavailable" in client.get(f"/tailorkit/resume/jobs/{job['id']}").get_data(as_text=True)


def test_each_run_folder_gets_a_resume_version_row(tailorkit_app):
    """record() keeps the row in step with job.json; sync_versions() adds rows
    for runs made before Phase 3."""
    from core.models import Company, ResumeVersion

    folder = os.path.join(jobs.config.OUTPUTS_DIR, "20261101-090000-abcd")
    os.makedirs(folder)
    old = {"id": "20261101-090000-abcd", "created_at": "2026-11-01T09:00:00", "status": "done", "company": "Initech, Inc.",
           "role": "Data Engineer", "base_label": "Software Engineer", "parent_id": None}
    with open(os.path.join(folder, "job.json"), "w") as fh:
        json.dump(old, fh)
    try:
        with tailorkit_app.app_context():
            assert jobs.sync_versions() >= 1
            jobs.sync_versions()   # twice adds nothing
            row = ResumeVersion.query.filter_by(run_id=old["id"]).one()
            assert row.company.normalized_name == "initech" and row.role == "Data Engineer"
            assert row.created_at.date().isoformat() == "2026-11-01"   # stored as naive UTC
            assert Company.query.filter_by(normalized_name="initech").count() == 1
    finally:
        shutil.rmtree(folder)
        with tailorkit_app.app_context():
            jobs.delete(old["id"])


def test_tailor_needs_a_base_resume(client):
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "x" * 100})
    assert resp.status_code == 400 and "Add your base resume first" in resp.get_data(as_text=True)


def test_job_ids_cannot_escape_the_outputs_folder(client):
    assert client.get("/tailorkit/resume/jobs/..%2F..%2Fetc").status_code == 404
    assert jobs.load("../x") is None


def _read_base(monkeypatch, resume):
    monkeypatch.setattr(tailor, "extract_resume", lambda path: resume)
    library.structured(library.current())


def test_project_picker_ticks_the_defaults(client, library_pdf, monkeypatch):
    assert 'name="projects"' not in client.get("/tailorkit/resume/").get_data(as_text=True)  # not read yet
    resume = sample_resume(projects=3)
    resume["projects"][2]["bullets"] = ["Built it for **Bridgestone** on Django."]
    _read_base(monkeypatch, resume)
    monkeypatch.setattr("apps.tailorkit.config.DEFAULT_PROJECTS", ["project 0", "bridgestone"])
    page = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert 'value="Project 0" checked' in page and 'value="Project 2" checked' in page
    assert 'value="Project 1" >' in page
    # Ticked ones first, in DEFAULT_PROJECTS order; then the rest.
    assert page.index('value="Project 0"') < page.index('value="Project 2"') < page.index('value="Project 1"')
    monkeypatch.setattr("apps.tailorkit.config.DEFAULT_PROJECTS", ["bridgestone", "project 0"])
    page = client.get("/tailorkit/resume/").get_data(as_text=True)
    assert page.index('value="Project 2"') < page.index('value="Project 0"') < page.index('value="Project 1"')


def test_project_picker_rejects_unknown_names(client, library_pdf, monkeypatch):
    _read_base(monkeypatch, sample_resume())
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "x" * 100, "projects_shown": "1", "projects": ["Made up"]})
    assert resp.status_code == 400 and "pick the projects again" in resp.get_data(as_text=True)


@needs_office
def test_only_chosen_projects_reach_the_model(client, library_pdf, monkeypatch):
    _read_base(monkeypatch, sample_resume(projects=3))
    seen = []

    def fake_tailor(base, jd, instructions, current=None):
        seen.append(([p["name"] for p in base["projects"]], instructions))
        return TailorResult(resume=Resume.model_validate(base))

    monkeypatch.setattr(tailor, "tailor", fake_tailor)
    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "We need a Go engineer. " * 5, "instructions": "Lead with Go",
                                      "projects_shown": "1", "projects": ["Project 2", "Project 0"]})
    job = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert job["status"] == "done", job["error"]
    assert job["projects"] == ["Project 2", "Project 0"]  # the order picked, not the resume's
    assert seen[0][0] == ["Project 2", "Project 0"]
    assert seen[0][1].startswith("Lead with Go") and "Project 2; Project 0." in seen[0][1]
    docx = _docx_text(jobs.path(job["id"], "resume.docx"))
    assert docx.index("Project 2") < docx.index("Project 0") and "Project 1" not in docx

    resp = client.post(f"/tailorkit/resume/jobs/{job['id']}/revise", data={"instructions": "Shorter"})
    child = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert child["projects"] == ["Project 2", "Project 0"] and seen[1][0] == ["Project 2", "Project 0"]

    resp = client.post("/tailorkit/resume/jobs", data={"job_description": "We need a Go engineer. " * 5, "projects_shown": "1"})
    none = _wait(resp.headers["Location"].rsplit("/", 1)[-1])
    assert none["projects"] == [] and "Leave out the projects section" in seen[2][1]


@pytest.fixture
def finished_job():
    """A done run, written straight into the (temporary) outputs folder - no model call."""
    from apps.tailorkit import config

    job_id = "20261126-120000-ab12"
    folder = os.path.join(config.OUTPUTS_DIR, job_id)
    os.makedirs(folder, exist_ok=True)
    job = {"id": job_id, "created_at": "2026-11-26T12:00:00", "status": jobs.DONE, "step": "Done",
           "base_label": library.LABEL, "job_description": "We need a Go engineer.", "instructions": "",
           "parent_id": None, "email": "", "projects": None, "company": "Globex", "role": "SWE",
           "candidate": "Jane Doe", "changes": [], "notes": [], "pages": 1, "error": None}
    with open(os.path.join(folder, "job.json"), "w") as fh:
        json.dump(job, fh)
    yield job_id
    shutil.rmtree(folder, ignore_errors=True)


def test_a_finished_resume_opens_in_the_phone_viewer(client, finished_job):
    """Phase 1b: on a phone the inline PDF frame gives way to an Open PDF button; laptops keep the frame."""
    html = client.get(f"/tailorkit/resume/jobs/{finished_job}").get_data(as_text=True)
    assert 'class="pdf-phone"' in html
    assert f'<a class="btn btn-primary" href="/tailorkit/resume/jobs/{finished_job}/view">Open PDF</a>' in html  # the viewer, with a way back
    assert f'href="/tailorkit/resume/jobs/{finished_job}/resume.pdf?download=1"' in html  # Download PDF stays at the top
    assert "<iframe" in html


def test_the_base_resume_table_scrolls_sideways_on_a_phone(client, library_pdf):
    html = client.get("/tailorkit/resume/library").get_data(as_text=True)
    assert '<div class="table-scroll">' in html and "apps/tailorkit/instance/base_resume/" in html


def test_the_pdf_viewer_has_a_way_back_and_shows_the_pages(client, finished_job):
    """Phase 1d: Open PDF shows the resume as page images with "Back to resume", not a bare PDF."""
    import pypdfium2 as pdfium
    from apps.tailorkit import config

    folder = os.path.join(config.OUTPUTS_DIR, finished_job)
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(612, 792)
    pdf.save(os.path.join(folder, "resume.pdf"))
    pdf.close()
    html = client.get(f"/tailorkit/resume/jobs/{finished_job}/view").get_data(as_text=True)
    assert f'href="/tailorkit/resume/jobs/{finished_job}">← Back to resume</a>' in html
    assert f'src="/tailorkit/resume/jobs/{finished_job}/page-1.png"' in html and "page-2.png" not in html
    png = client.get(f"/tailorkit/resume/jobs/{finished_job}/page-1.png")
    assert png.status_code == 200 and png.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/tailorkit/resume/jobs/{finished_job}/page-2.png").status_code == 404
    assert client.get("/tailorkit/resume/jobs/20261126-000000-none/view").status_code == 404


def test_save_pdf_and_word_open_the_share_sheet_on_a_phone(client, finished_job, monkeypatch):
    """Issues #43, #44: in the iPhone app a download opens full screen with no way back, so on a
    touch screen the two buttons become Save PDF / Save Word and open the share sheet
    (static/save-file.js). Laptops keep the plain download links; a PDF that can't be shared
    falls back to the viewer, which has a way back."""
    from apps.tailorkit import config
    from apps.tailorkit.web import pdf_pages

    folder = os.path.join(config.OUTPUTS_DIR, finished_job)
    for name, data in (("resume.pdf", b"%PDF-1.4 test"), ("resume.docx", b"PK test")):
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)
    monkeypatch.setattr(pdf_pages, "count", lambda path: 1)
    base = f"/tailorkit/resume/jobs/{finished_job}"
    for page in (base, f"{base}/view"):   # the run page and the viewer share the buttons
        html = client.get(page).get_data(as_text=True)
        assert f'href="{base}/resume.pdf?download=1"' in html and f'href="{base}/resume.docx"' in html   # laptops: downloads
        assert 'data-filename="Jane_Doe_Globex.pdf"' in html and 'data-filename="Jane_Doe_Globex.docx"' in html
        assert 'data-phone-label="Save PDF"' in html and 'data-phone-label="Save Word"' in html
        assert f'data-fallback="{base}/view"' in html
        assert "/tailorkit/static/save-file.js" in html
    assert 'class="small muted pdf-link"' in client.get(f"{base}/view").get_data(as_text=True)   # the bare-file link: laptops only
    pdf = client.get(f"{base}/resume.pdf?download=1")
    assert pdf.status_code == 200 and pdf.headers["Content-Disposition"].startswith("attachment") and pdf.data == b"%PDF-1.4 test"
    docx = client.get(f"{base}/resume.docx")
    assert docx.status_code == 200 and "Jane_Doe_Globex.docx" in docx.headers["Content-Disposition"]
    script = client.get("/tailorkit/static/save-file.js")
    assert script.status_code == 200 and b"navigator.share" in script.data and b"pointer: coarse" in script.data
    script.close()


def test_base_resume_is_on_the_resume_page_not_the_navbar(client, library_pdf):
    html = client.get("/tailorkit/resume/").get_data(as_text=True)
    tabs = html[html.index('class="tabs"'):html.index("</nav>", html.index('class="tabs"'))]
    assert "Base resume" not in tabs and "/tailorkit/resume/library" not in tabs
    line = html[html.index('id="base-resume-line"'):html.index("</p>", html.index('id="base-resume-line"'))]
    assert "Software Engineer" in line and 'href="/tailorkit/resume/library"' in line
    page = client.get("/tailorkit/resume/library").get_data(as_text=True)
    assert 'href="/tailorkit/resume/">← Resume' in page
    assert re.search(r'class="tab-link active"[^>]*>Resume<', page)
