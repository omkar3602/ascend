"""App configuration. Secrets live in the gitignored .env at the Ascend repo
root (.env.example lists what it can hold); the launchd plist only carries PORT,
TZ and VAPID_CONTACT_EMAIL."""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, "..", "..", ".env"))

# TAILORKIT_INSTANCE_DIR is for tests (the root conftest.py points it at a temp folder).
INSTANCE_DIR = os.environ.get("TAILORKIT_INSTANCE_DIR") or os.path.join(BASE_DIR, "instance")
# Your one base resume (the Software Engineer one): base_resume/<file>.pdf.
# base.json beside the PDF is what the model reads.
BASE_RESUME_DIR = os.path.join(INSTANCE_DIR, "base_resume")
# Resumes for one kind of job (#177), picked on the tailor form: see library.VARIANTS.
VARIANTS_DIR = os.path.join(INSTANCE_DIR, "variants")
# One folder per generated resume: job.json, resume.json, resume.docx, resume.pdf.
OUTPUTS_DIR = os.path.join(INSTANCE_DIR, "outputs")
# The system prompts, kept as plain files so they can be read and edited
# without touching code. Re-read on every call - no restart needed.
PROMPTS_DIR = os.path.join(BASE_DIR, "prompts")

for path in (INSTANCE_DIR, BASE_RESUME_DIR, VARIANTS_DIR, OUTPUTS_DIR):
    os.makedirs(path, exist_ok=True)

# Every model call goes to one Azure OpenAI deployment, billed to your Azure
# subscription. The deployment name is whatever you called it in the Foundry
# portal (the model is chosen there, not here).
AZURE_OPENAI_ENDPOINT = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()
AZURE_OPENAI_API_KEY = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
AZURE_OPENAI_DEPLOYMENT = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-6.1-sol").strip()

# The email addresses you put on resumes, comma-separated. The tailor form
# offers them as a dropdown; the first is the default. Empty = always use
# the one in the base resume.
RESUME_EMAILS = [e.strip() for e in os.environ.get("RESUME_EMAILS", "").split(",") if e.strip()]

# Turns each resume.docx into resume.pdf (and checks it fits one page).
SOFFICE = os.environ.get("SOFFICE", "/Applications/LibreOffice.app/Contents/MacOS/soffice")

# Projects ticked by default on the tailor form. Each is matched,
# case-insensitively, against a project's name and bullets in the base resume.
DEFAULT_PROJECTS = [k.strip().lower() for k in
                    os.environ.get("DEFAULT_PROJECTS", "mobile application,bridgestone").split(",") if k.strip()]
