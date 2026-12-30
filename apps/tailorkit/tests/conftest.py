import os
import tempfile

# Before anything imports config: a throwaway instance folder and a fake key.
# (The root conftest.py already points this at a temp folder.)
os.environ.setdefault("TAILORKIT_INSTANCE_DIR", tempfile.mkdtemp(prefix="tailorkit-test-"))
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test-resource.openai.azure.com/"
os.environ["AZURE_OPENAI_API_KEY"] = "test-key"

import shutil  # noqa: E402

import pytest  # noqa: E402

from apps.tailorkit import config  # noqa: E402

needs_office = pytest.mark.skipif(not os.path.exists(config.SOFFICE), reason="LibreOffice not installed")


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
    """The base resume in the (temporary) instance folder, as a real one-page PDF."""
    from apps.tailorkit.services import document

    if not os.path.exists(config.SOFFICE):
        pytest.skip("LibreOffice not installed")

    folder = config.BASE_RESUME_DIR
    os.makedirs(folder, exist_ok=True)
    document.build(sample_resume(), folder, name="Jane_Doe")
    for leftover in os.listdir(folder):
        if not leftover.endswith(".pdf"):
            os.remove(os.path.join(folder, leftover))
    yield os.path.join(folder, "Jane_Doe.pdf")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)


@pytest.fixture
def variant_pdfs(library_pdf):
    """The base resume, plus Data Engineer and ML/AI variants (no Backend one)."""
    folder = config.VARIANTS_DIR
    os.makedirs(folder, exist_ok=True)
    for name in ("Jane_Doe_Data_Engineer.pdf", "Jane_Doe_ML_AI_Engineer.pdf", "Jane_Doe.pdf"):
        shutil.copy(library_pdf, os.path.join(folder, name))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
