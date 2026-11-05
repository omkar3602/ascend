import os
import sys
import tempfile

# Before anything imports config: a throwaway instance folder and a fake key.
os.environ["INSTANCE_DIR"] = tempfile.mkdtemp(prefix="resume-tailor-test-")
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test-resource.openai.azure.com/"
os.environ["AZURE_OPENAI_API_KEY"] = "test-key"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import shutil  # noqa: E402

import pytest  # noqa: E402

import config  # noqa: E402

needs_latex = pytest.mark.skipif(not os.path.exists(config.PDFLATEX), reason="pdflatex not installed")


def sample_resume(bullets_per_job=3, projects=2):
    """A fictional candidate - never the real user."""
    return {
        "name": "Jane Doe",
        "contact": [{"text": "555-123-4567"}, {"text": "jane@example.com", "url": "mailto:jane@example.com"}],
        "summary": "",
        "education": [{"school": "State University", "location": "Austin, TX", "degree": "B.S. in Computer Science", "dates": "2018 – 2022", "details": ""}],
        "skills": [{"category": "Languages", "items": "Python, Go, SQL"}, {"category": "Cloud", "items": "AWS, Docker, Kubernetes"}],
        "experience": [
            {"title": f"Engineer {i}", "dates": f"20{20 + i} – 20{21 + i}", "company": f"Acme {i}", "location": "Austin, TX",
             "bullets": [f"Built **service {i}.{b}** handling **{b + 1}M+** requests a day with Python & Go, cutting p99 latency by 30% across the platform." for b in range(bullets_per_job)]}
            for i in range(4)
        ],
        "projects": [
            {"name": f"Project {p}", "tech": "Python, Flask", "dates": "", "url": None,
             "bullets": [f"Shipped **feature {p}** to 1,000+ users; wrote the pipeline end to end with tests and CI."]}
            for p in range(projects)
        ],
        "section_order": ["education", "skills", "experience", "projects"],
    }


@pytest.fixture
def library_pdf():
    """One base resume in the (temporary) library, as a real one-page PDF."""
    from services import latex

    folder = os.path.join(config.RESUME_LIBRARY_DIR, "Backend_Engineer")
    os.makedirs(folder, exist_ok=True)
    latex.compile_pdf(latex.render_tex(sample_resume()), folder, "Jane_Doe")
    for leftover in os.listdir(folder):
        if not leftover.endswith(".pdf"):
            os.remove(os.path.join(folder, leftover))
    yield os.path.join(folder, "Jane_Doe.pdf")
    shutil.rmtree(folder, ignore_errors=True)
