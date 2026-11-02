import io
import json
import os

import pytest

import config
from models import ResumeProfile


@pytest.fixture(autouse=True)
def _clean_default_resume():
    """config.DEFAULT_RESUME_PATH lives on disk, not in the DB, so the
    per-test db.drop_all()/create_all() in the `app` fixture doesn't reset
    it - clean it up around every test in this file so upload/delete tests
    can't see a file a previous test left behind."""
    def _remove():
        if os.path.exists(config.DEFAULT_RESUME_PATH):
            os.remove(config.DEFAULT_RESUME_PATH)

    _remove()
    yield
    _remove()


def test_save_resume_accepts_grouped_skills_json(client, app):
    skills_json = json.dumps([
        {"category": "Languages", "items": ["Python", "Java"]},
        {"category": "Frameworks", "items": ["Flask"]},
    ])
    resp = client.post("/settings/resume", data={
        "full_name": "Omkar Jahagirdar", "email": "o@example.com", "skills_json": skills_json,
        "experience_json": "", "education_json": "", "projects_json": "",
    })
    assert resp.status_code == 302
    profile = ResumeProfile.get_or_create()
    assert profile.skills == [
        {"category": "Languages", "items": ["Python", "Java"]},
        {"category": "Frameworks", "items": ["Flask"]},
    ]


def test_save_resume_rejects_invalid_skills_json(client, app):
    resp = client.post("/settings/resume", data={
        "full_name": "Omkar", "skills_json": "not json",
        "experience_json": "", "education_json": "", "projects_json": "",
    })
    assert resp.status_code == 200  # re-renders the form with the error, doesn't redirect
    assert b"Skills" in resp.data
    assert ResumeProfile.get_or_create().skills == []


def test_save_resume_with_empty_skills_clears_them(client, app):
    profile = ResumeProfile.get_or_create()
    profile.skills_json = json.dumps(["Python"])
    from db import db
    db.session.commit()

    resp = client.post("/settings/resume", data={
        "full_name": "Omkar", "skills_json": "",
        "experience_json": "", "education_json": "", "projects_json": "",
    })
    assert resp.status_code == 302
    assert ResumeProfile.get_or_create().skills == []


def test_form_from_profile_wraps_a_legacy_flat_skill_list_for_editing(client, app):
    profile = ResumeProfile.get_or_create()
    profile.skills_json = json.dumps(["Python", "Flask"])
    from db import db
    db.session.commit()

    page = client.get("/settings").get_data(as_text=True)
    assert "&#34;category&#34;: &#34;&#34;" in page
    assert "&#34;Python&#34;" in page and "&#34;Flask&#34;" in page


# --- resume library (list / upload / default / view) -------------------------

def test_settings_page_shows_an_empty_library(client, app):
    page = client.get("/settings").get_data(as_text=True)
    assert "Resume library" in page and "No resumes yet" in page


def test_upload_adds_to_the_library_with_the_exact_bytes_and_replaces_by_name(client, app):
    from services import resume_library

    original = b"%PDF-1.5 software resume"
    resp = client.post("/settings/resumes", data={"label": "Software Engineer", "resume_pdf": (io.BytesIO(original), "x.pdf")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    entry = resume_library.get("Software_Engineer")
    with open(entry.path, "rb") as fh:
        assert fh.read() == original
    client.post("/settings/resumes", data={"label": "software engineer!", "resume_pdf": (io.BytesIO(b"%PDF-new"), "y.pdf")},
                content_type="multipart/form-data")
    assert [e.key for e in resume_library.entries()] == ["Software_Engineer"]
    with open(resume_library.get("Software_Engineer").path, "rb") as fh:
        assert fh.read() == b"%PDF-new"
    page = client.get("/settings").get_data(as_text=True)
    assert "Software Engineer" in page and "default" in page


def test_upload_rejects_non_pdf_and_missing_file(client, app):
    from services import resume_library

    client.post("/settings/resumes", data={"label": "X", "resume_pdf": (io.BytesIO(b"nope"), "x.txt")}, content_type="multipart/form-data")
    client.post("/settings/resumes", data={"label": "X"}, content_type="multipart/form-data")
    assert resume_library.entries() == []


def test_set_default_and_view_a_library_resume(client, app, library):
    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar Jahagirdar"
    from db import db
    db.session.commit()

    client.post("/settings/resumes/default", data={"key": "Data_Engineer"})
    assert ResumeProfile.get_or_create().default_resume_key == "Data_Engineer"
    client.post("/settings/resumes/default", data={"key": "../../etc"})  # not in the library -> ignored
    assert ResumeProfile.get_or_create().default_resume_key == "Data_Engineer"

    resp = client.get("/settings/resumes/Data_Engineer.pdf")
    assert resp.status_code == 200 and resp.data == b"%PDF-Data_Engineer"
    assert "Omkar_Jahagirdar.pdf" in resp.headers.get("Content-Disposition", "")
    assert client.get("/settings/resumes/Nope.pdf").status_code == 404
