"""Render structured resume content to a PDF via headless Chrome.

Reuses the Playwright + real-Chrome setup auto-apply already relies on
instead of pulling in WeasyPrint (which needs Cairo/Pango from Homebrew).
The template inlines all of its CSS because `page.set_content()` renders in
a browser that has no route back to this Flask process for /static assets.

This module only renders and counts pages - it always prints at full size.
Fitting content to one page is the caller's job (see
automation/draft_worker.py._step_resume): if the render comes back over
MAX_PAGES, it asks services/resume_tailor.shorten_resume() to say the same
things in less space and re-renders, rather than shrinking the print scale.
A resume that's small enough to reflow onto one page but too small to read
isn't actually "fitting."
"""
import os

from flask import render_template

from services import browser

PDF_MARGIN = {"top": "0.45in", "bottom": "0.45in", "left": "0.55in", "right": "0.55in"}
MAX_PAGES = 1


def render_resume_html(resume_content):
    return render_template("resume/resume.html", resume=resume_content)


def page_count(pdf_path):
    from pypdf import PdfReader

    return len(PdfReader(pdf_path).pages)


def render_resume_pdf(resume_content, output_path):
    """Writes the PDF at full print scale and returns (output_path, pages).
    Raises on failure - the worker decides whether a missing resume is
    fatal."""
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
            )
        finally:
            chrome.close()
    return output_path, page_count(output_path)
