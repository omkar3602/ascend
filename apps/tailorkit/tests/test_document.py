import zipfile

from docx import Document

from apps.tailorkit.services import document
from apps.tailorkit.tests.conftest import needs_office, sample_resume


def test_bold_markup_becomes_bold_runs_and_an_unpaired_marker_is_dropped():
    assert document.bold_parts("Built **Kafka** at **2M+** scale") == [
        ("Built ", False), ("Kafka", True), (" at ", False), ("2M+", True), (" scale", False)]
    assert document.bold_parts("odd **marker here") == [("odd marker here", False)]
    assert document.plain("**Title**") == "Title"


def test_control_characters_become_spaces():
    assert document.clean("Primary\x14Languages") == "Primary Languages"


def test_only_http_and_mailto_links_survive():
    assert document.url("https://x.com/a%20b#c") == "https://x.com/a%20b#c"
    assert document.url("mailto:jane@example.com") == "mailto:jane@example.com"
    assert document.url("javascript:alert(1)") is None and document.url("") is None


def test_consecutive_roles_at_one_company_are_grouped():
    jobs = [
        {"title": "Lead", "company": "Acme", "dates": "Jan. 2024 – Jun. 2024", "location": "NYC"},
        {"title": "Intern", "company": "Acme", "dates": "Jun. 2023 – Jul. 2023", "location": "Austin"},
        {"title": "Dev", "company": "Globex", "dates": "2022 – 2023", "location": ""},
    ]
    groups = document.group_jobs(jobs)
    assert [len(g["roles"]) for g in groups] == [2, 1]
    assert groups[0]["dates"] == "Jun. 2023 – Jun. 2024"


def test_docx_has_the_resume_text_and_real_bold(tmp_path):
    resume = sample_resume()
    resume["projects"][0]["url"] = "https://github.com/jane/project"
    path = document.render_docx(resume, str(tmp_path))
    doc = Document(path)
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Jane Doe" in text and "EXPERIENCE" in text and "Engineer 0" in text
    bold = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    assert "service 0.0" in bold
    assert "**" not in text and "Link" in text
    with zipfile.ZipFile(path) as z:  # links are real hyperlinks
        assert "hyperlink" in z.read("word/_rels/document.xml.rels").decode()


@needs_office
def test_renders_a_one_page_pdf(tmp_path):
    pdf = document.build(sample_resume(), str(tmp_path))
    pages, overflow = document.page_info(pdf)
    assert pages == 1 and overflow == ""
    assert (tmp_path / "resume.docx").exists()


@needs_office
def test_tighter_levels_fit_more(tmp_path):
    long = sample_resume(bullets_per_job=8, projects=4)
    counts = [document.page_info(document.build(long, str(tmp_path / str(lvl)), lvl))[0] for lvl in range(len(document.LEVELS))]
    assert counts[0] > 1 and counts == sorted(counts, reverse=True)
