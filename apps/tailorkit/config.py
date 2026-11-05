"""App configuration. Secrets live in a gitignored .env next to this file;
the launchd plist only carries PORT/TZ/URL_PREFIX."""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

INSTANCE_DIR = os.environ.get("INSTANCE_DIR") or os.path.join(BASE_DIR, "instance")
# Your base resumes: resume_library/<Role_Name>/<file>.pdf, same layout as
# email-sender's library. base.json beside each PDF is what the model reads.
RESUME_LIBRARY_DIR = os.path.join(INSTANCE_DIR, "resume_library")
# One folder per generated resume: job.json, resume.json, resume.tex, resume.pdf.
OUTPUTS_DIR = os.path.join(INSTANCE_DIR, "outputs")
# The system prompts, kept as plain files so they can be read and edited
# without touching code. Re-read on every call - no restart needed.
PROMPTS_DIR = os.path.join(BASE_DIR, "prompts")

for path in (INSTANCE_DIR, RESUME_LIBRARY_DIR, OUTPUTS_DIR):
    os.makedirs(path, exist_ok=True)

# Every model call goes to one Azure OpenAI deployment, billed to your Azure
# subscription. The deployment name is whatever you called it in the Foundry
# portal (the model is chosen there, not here).
AZURE_OPENAI_ENDPOINT = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()
AZURE_OPENAI_API_KEY = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
AZURE_OPENAI_DEPLOYMENT = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-6.1-sol").strip()

PDFLATEX = os.environ.get("PDFLATEX", "/Library/TeX/texbin/pdflatex")
