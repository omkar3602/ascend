"""File names for the resume PDF.

Saved on disk as `<Full_Name>_<Company>.pdf` so a folder of them is
self-describing; attached to the email as just `<Full_Name>.pdf`, which is
what a recruiter expects to see and doesn't leak that the same resume was
tailored per company.
"""
import re


def safe_name(text):
    text = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip())
    return text.strip("_")


def resume_filename(full_name, company_name=None):
    parts = [safe_name(full_name) or "Resume"]
    if company_name:
        company = safe_name(company_name)
        if company:
            parts.append(company)
    return "_".join(parts) + ".pdf"
