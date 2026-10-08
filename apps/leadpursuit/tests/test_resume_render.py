from services.resume_render import render_resume_html, render_resume_pdf

SAMPLE = {
    "full_name": "Omkar J",
    "email": "o@example.com",
    "phone": "555-0100",
    "location": "New York, NY",
    "linkedin_url": "https://www.linkedin.com/in/omkar",
    "website_url": "",
    "headline": "Software Engineer",
    "summary": "Builds small, reliable tools.",
    "skills": ["Python", "Flask", "SQL"],
    "experience": [{"title": "Intern", "company": "Acme", "location": "NYC", "start": "Jun 2025", "end": "Aug 2025", "bullets": ["Did A", "Did B"]}],
    "projects": [{"name": "Auto Apply", "description": "Job triage app", "url": "https://example.com", "bullets": ["Built it"]}],
    "education": [{"school": "Uni", "degree": "M.S.", "field": "CS", "start": "2024", "end": "2026", "details": "GPA 3.9"}],
}


def test_html_has_no_external_asset_links(app):
    html = render_resume_html(SAMPLE)
    assert "/static/" not in html
    assert "Omkar J" in html and "Did A" in html and "linkedin.com/in/omkar" in html


def test_contact_line_puts_location_first_then_phone_email_links(app):
    html = render_resume_html(SAMPLE)
    assert html.index("New York, NY") < html.index("555-0100") < html.index("o@example.com") < html.index("linkedin.com/in/omkar")


def test_flat_skills_render_as_one_plain_line(app):
    html = render_resume_html(SAMPLE)
    assert "Python, Flask, SQL" in html
    assert '<span class="skill-category">' not in html


def test_grouped_skills_render_with_bold_category_labels(app):
    grouped = dict(SAMPLE, skills=[
        {"category": "Languages", "items": ["Python", "Java"]},
        {"category": "Frameworks", "items": ["Flask", "Django"]},
    ])
    html = render_resume_html(grouped)
    assert '<span class="skill-category">Languages</span>: Python, Java' in html
    assert '<span class="skill-category">Frameworks</span>: Flask, Django' in html


def test_education_renders_school_and_location_on_one_row_degree_and_dates_on_the_next(app):
    edu = dict(SAMPLE, education=[
        {"school": "Stony Brook University", "location": "Stony Brook, NY", "degree": "MS", "field": "Computer Science", "start": "Aug. 2024", "end": "May 2026"},
    ])
    html = render_resume_html(edu)
    assert html.index("Stony Brook University") < html.index("Stony Brook, NY") < html.index("MS in Computer Science")
    assert "Aug. 2024" in html and "May 2026" in html


def test_experience_renders_title_and_dates_on_one_row_company_and_location_on_the_next(app):
    html = render_resume_html(SAMPLE)
    assert html.index("Intern") < html.index("Jun 2025") < html.index("Acme") < html.index("NYC")


def test_project_line_uses_a_pipe_between_name_and_tech_stack(app):
    html = render_resume_html(SAMPLE)
    assert 'Auto Apply</a></span> <span class="entry-sub">| Job triage app</span>' in html


def test_pdf_renders_at_full_scale_through_headless_chrome(app, tmp_path):
    out = tmp_path / "resume.pdf"
    path, pages = render_resume_pdf(SAMPLE, str(out))
    data = out.read_bytes()
    assert data[:4] == b"%PDF"
    assert len(data) > 5000
    assert path == str(out)
    assert pages == 1  # this sample easily fits on one page


def test_page_count_reads_the_written_pdf(app, tmp_path):
    out = tmp_path / "resume.pdf"
    render_resume_pdf(SAMPLE, str(out))
    from services.resume_render import page_count

    assert page_count(str(out)) == 1


# --- fit_to_one_page: the hard one-page check --------------------------------

def _write_minimal_pdf(path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(path, "wb") as fh:
        writer.write(fh)


def test_fit_to_one_page_returns_immediately_when_it_already_fits(app, monkeypatch, tmp_path):
    from services import resume_render

    calls = []

    def fake_render(content, path, scale=1.0):
        calls.append(scale)
        _write_minimal_pdf(path)
        return path, 1

    monkeypatch.setattr(resume_render, "render_resume_pdf", fake_render)
    out = tmp_path / "r.pdf"
    content, pages, notes = resume_render.fit_to_one_page(SAMPLE, str(out))

    assert calls == [1.0]  # no shortening attempted
    assert content == SAMPLE and pages == 1 and notes == []


def test_fit_to_one_page_accepts_a_result_that_shortening_fixes(app, monkeypatch, tmp_path):
    from services import resume_render, resume_tailor
    from services.llm_schema import ShortenedResumeContent

    render_calls = []

    def fake_render(content, path, scale=1.0):
        render_calls.append(1)
        _write_minimal_pdf(path)
        return path, (2 if len(render_calls) == 1 else 1)

    monkeypatch.setattr(resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(resume_tailor, "shorten_resume",
                        lambda content, opening: ShortenedResumeContent(summary="Shorter.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]))

    out = tmp_path / "r.pdf"
    content, pages, notes = resume_render.fit_to_one_page(dict(SAMPLE), str(out))

    assert pages == 1 and content["summary"] == "Shorter."
    assert any("rephrased" in n for n in notes)


def test_fit_to_one_page_rejects_and_falls_back_to_the_default_file_when_shortening_never_fits(app, monkeypatch, tmp_path):
    from services import resume_render, resume_tailor
    from services.llm_schema import ShortenedResumeContent

    def fake_render(content, path, scale=1.0):
        _write_minimal_pdf(path)
        return path, 2  # never satisfied

    monkeypatch.setattr(resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(resume_tailor, "shorten_resume",
                        lambda content, opening: ShortenedResumeContent(summary="Still long.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]))

    default_path = tmp_path / "default.pdf"
    _write_minimal_pdf(str(default_path))
    out = tmp_path / "r.pdf"

    content, pages, notes = resume_render.fit_to_one_page(SAMPLE, str(out), default_resume_path=str(default_path))

    assert content is None  # nothing derived from SAMPLE was actually used
    assert pages == 1  # the default file is a real one-page PDF
    assert any("rejected" in n and "default resume was attached instead" in n for n in notes)
    with open(out, "rb") as fh, open(default_path, "rb") as expected:
        assert fh.read() == expected.read()


def test_fit_to_one_page_shrinks_scale_as_a_last_resort_with_no_default_file(app, monkeypatch, tmp_path):
    from services import resume_render, resume_tailor
    from services.llm_schema import ShortenedResumeContent

    scales_seen = []

    def fake_render(content, path, scale=1.0):
        scales_seen.append(scale)
        _write_minimal_pdf(path)
        return path, (1 if scale <= 0.9 else 2)

    monkeypatch.setattr(resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(resume_tailor, "shorten_resume",
                        lambda content, opening: ShortenedResumeContent(summary="Still long.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]))

    out = tmp_path / "r.pdf"
    content, pages, notes = resume_render.fit_to_one_page(SAMPLE, str(out), default_resume_path=None)

    assert pages == 1
    assert min(scales_seen) == 0.9  # stepped down from 1.0 by SCALE_STEP until it fit
    assert any("shrunk to 90% scale" in n for n in notes)


def test_fit_to_one_page_reports_when_even_the_scale_floor_does_not_fit(app, monkeypatch, tmp_path):
    from services import resume_render, resume_tailor
    from services.llm_schema import ShortenedResumeContent

    def fake_render(content, path, scale=1.0):
        _write_minimal_pdf(path)
        return path, 2  # never satisfied, even at the floor

    monkeypatch.setattr(resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(resume_tailor, "shorten_resume",
                        lambda content, opening: ShortenedResumeContent(summary="Still long.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]))

    out = tmp_path / "r.pdf"
    content, pages, notes = resume_render.fit_to_one_page(SAMPLE, str(out), default_resume_path=None)

    assert pages == 2
    assert any("still 2 pages" in n for n in notes)
