"""Turn pasted resume text into the structured profile the app stores.

A convenience for first-time setup: the user copies the text out of their
existing PDF, and one structured call fills the Settings form. Nothing is
saved until they review and submit it.
"""
from services import llm
from services.llm_schema import ResumeImport

SYSTEM_PROMPT = """Extract this resume into the structured schema exactly as written.

- Copy facts verbatim; do not embellish, summarize, or add anything absent from the text.
- Keep every bullet point as its own entry, in the original order.
- If the resume has no summary, leave summary null - do not write one.
- Skills: one entry per skill/tool/language, deduplicated.
- Dates as they appear (e.g. "May 2025"); use "Present" for current roles."""


def import_resume_text(text):
    result = llm.complete_json(
        SYSTEM_PROMPT, f"Resume text:\n\n{text.strip()}", ResumeImport, max_tokens=8000, temperature=0.1
    )
    return result.model_dump()
