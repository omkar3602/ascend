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
