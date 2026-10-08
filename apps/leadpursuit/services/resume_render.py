"""Render structured resume content to a PDF via headless Chrome, and
strictly enforce one page for anything that goes through AI tailoring.

Reuses the Playwright + real-Chrome setup auto-apply already relies on
instead of pulling in WeasyPrint (which needs Cairo/Pango from Homebrew).
The template inlines all of its CSS because `page.set_content()` renders in
a browser that has no route back to this Flask process for /static assets.

render_resume_pdf() just renders and counts pages. fit_to_one_page() is the
hard check: a tailored resume that's still over one page after several
rewrite passes is never sent - it's rejected outright, and something that
IS one page goes out instead (the user's verified real resume file if one's
on record, or a deterministically scaled-down render as a last resort).
Every caller that renders a resume for actual use (draft_worker, the
Settings preview) goes through fit_to_one_page(), not render_resume_pdf()
directly, so "one page" is enforced in exactly one place.
"""
import os
import shutil

from flask import render_template

from services import browser

PDF_MARGIN = {"top": "0.4in", "bottom": "0.4in", "left": "0.5in", "right": "0.5in"}
MAX_PAGES = 1

# How many rewrite passes to ask the model for before falling back. Kept
# generous - a rejected/fallback resume is a worse outcome than one extra
# LLM call.
MAX_SHORTEN_ATTEMPTS = 4

# Last-resort only, after rewriting AND the default-resume fallback have
# both failed to produce one page: shrink Chrome's print scale until it
# fits or this floor is hit. Smaller type is a worse outcome than a rewrite,
# which is why this only runs when nothing else worked.
SCALE_STEP = 0.05
MIN_SCALE = 0.75


def render_resume_html(resume_content):
    return render_template("resume/resume.html", resume=resume_content)


def page_count(pdf_path):
    from pypdf import PdfReader

    return len(PdfReader(pdf_path).pages)


def render_resume_pdf(resume_content, output_path, scale=1.0):
    """Writes the PDF and returns (output_path, pages). `scale` only exists
    for fit_to_one_page()'s last-resort fallback - every other caller should
    leave it at 1.0 and let content, not type size, do the fitting. Raises
    on failure - the caller decides whether a missing resume is fatal."""
    from playwright.sync_api import sync_playwright

    html = render_resume_html(resume_content)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with sync_playwright() as p:
        chrome = browser.launch(p)
        try:
            page = chrome.new_page()
            page.set_content(html, wait_until="load")
            page.pdf(
                path=output_path,
                format="Letter",
                print_background=True,
                margin=PDF_MARGIN,
                prefer_css_page_size=False,
                scale=scale,
            )
        finally:
            chrome.close()
    return output_path, page_count(output_path)


def fit_to_one_page(content, out_path, opening=None, default_resume_path=None):
    """Strictly enforce one page. Returns (final_content, pages, notes):

    - final_content is the (possibly shortened) content that was actually
      rendered, or None if the default resume file was substituted verbatim
      (nothing to snapshot in that case - it isn't derived from `content`).
    - notes is a list of human-readable strings for the caller to log.

    Order of attempts: render as given; if it's over one page, ask the model
    to say the same things in less space, up to MAX_SHORTEN_ATTEMPTS times,
    re-rendering after each. If it's STILL over one page after that, the
    tailored result is rejected outright - fall back to the user's verified
    real resume file if one's on record (services/settings uploads it), or
    failing that, shrink the print scale deterministically until it fits.
    One of those three always ends in <= MAX_PAGES; only the absolute
    last-resort scale shrink can theoretically still fail (MIN_SCALE floor),
    which is reported in `notes` rather than silently accepted.
    """
    from services import resume_tailor

    notes = []
    _, pages = render_resume_pdf(content, out_path)
    attempt = 0
    while pages > MAX_PAGES and attempt < MAX_SHORTEN_ATTEMPTS:
        attempt += 1
        try:
            shortened = resume_tailor.shorten_resume(content, opening)
            content = resume_tailor.apply_shortening(content, shortened)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Resume shortening failed ({exc}) on attempt {attempt}")
            break
        _, pages = render_resume_pdf(content, out_path)

    if pages <= MAX_PAGES:
        if attempt:
            notes.append(f"Resume was rephrased ({attempt} pass{'es' if attempt > 1 else ''}) to fit one page")
        return content, pages, notes

    # Hard check: a tailored resume over one page is never sent as-is.
    if default_resume_path and os.path.exists(default_resume_path):
        shutil.copyfile(default_resume_path, out_path)
        notes.append(
            f"Tailored resume was still {pages} pages after {attempt} rewrite attempt(s) - "
            "rejected, and your default resume was attached instead"
        )
        return None, page_count(out_path), notes

    scale = 1.0
    while pages > MAX_PAGES and round(scale - SCALE_STEP, 2) >= MIN_SCALE:
        scale = round(scale - SCALE_STEP, 2)
        _, pages = render_resume_pdf(content, out_path, scale=scale)
    if scale < 1.0:
        notes.append(
            f"Rewriting alone couldn't fit one page (no default resume on file to fall back to) - "
            f"shrunk to {int(scale * 100)}% scale to enforce it"
        )
    if pages > MAX_PAGES:
        notes.append(f"Resume is still {pages} pages even at the {int(MIN_SCALE * 100)}% scale floor")
    return content, pages, notes
