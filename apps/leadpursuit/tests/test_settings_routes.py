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


# --- default resume PDF (upload / download / delete) -------------------------

def test_settings_page_shows_no_default_resume_by_default(client, app):
    assert not os.path.exists(config.DEFAULT_RESUME_PATH)
    page = client.get("/settings").get_data(as_text=True)
    assert "No default resume uploaded yet" in page


def test_upload_default_resume_saves_the_exact_bytes(client, app):
    original = b"%PDF-1.5 fake resume bytes"
    resp = client.post(
        "/settings/resume/default",
        data={"default_resume_pdf": (io.BytesIO(original), "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    assert os.path.exists(config.DEFAULT_RESUME_PATH)
    with open(config.DEFAULT_RESUME_PATH, "rb") as fh:
        assert fh.read() == original

    page = client.get("/settings").get_data(as_text=True)
    assert "On file:" in page


def test_upload_default_resume_rejects_non_pdf(client, app):
    resp = client.post(
        "/settings/resume/default",
        data={"default_resume_pdf": (io.BytesIO(b"not a pdf"), "resume.txt")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    assert not os.path.exists(config.DEFAULT_RESUME_PATH)


def test_upload_default_resume_requires_a_file(client, app):
    resp = client.post("/settings/resume/default", data={}, content_type="multipart/form-data")
    assert resp.status_code == 302
    assert not os.path.exists(config.DEFAULT_RESUME_PATH)


def test_default_resume_file_download_uses_the_profile_name(client, app):
    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar Jahagirdar"
    from db import db
    db.session.commit()

    client.post(
        "/settings/resume/default",
        data={"default_resume_pdf": (io.BytesIO(b"%PDF-x"), "resume.pdf")},
        content_type="multipart/form-data",
    )
    resp = client.get("/settings/resume/default.pdf")
    assert resp.status_code == 200
    assert resp.data == b"%PDF-x"
    assert "Omkar_Jahagirdar.pdf" in resp.headers.get("Content-Disposition", "")


def test_default_resume_file_404s_when_none_uploaded(client, app):
    assert client.get("/settings/resume/default.pdf").status_code == 404


def test_delete_default_resume(client, app):
    client.post(
        "/settings/resume/default",
        data={"default_resume_pdf": (io.BytesIO(b"%PDF-x"), "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert os.path.exists(config.DEFAULT_RESUME_PATH)
    resp = client.delete("/settings/resume/default")
    assert resp.status_code == 200 and resp.get_json()["ok"] is True
    assert not os.path.exists(config.DEFAULT_RESUME_PATH)
