"""Render structured resume content to a PDF via headless Chrome.

Reuses the Playwright + real-Chrome setup auto-apply already relies on
instead of pulling in WeasyPrint (which needs Cairo/Pango from Homebrew).
The template inlines all of its CSS because `page.set_content()` renders in
a browser that has no route back to this Flask process for /static assets.
"""
import os

from flask import render_template

from services import browser

PDF_MARGIN = {"top": "0.5in", "bottom": "0.5in", "left": "0.6in", "right": "0.6in"}


def render_resume_html(resume_content):
    return render_template("resume/resume.html", resume=resume_content)


def render_resume_pdf(resume_content, output_path):
    """Writes the PDF and returns output_path. Raises on failure - the worker
    decides whether a missing resume is fatal for the run."""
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
    return output_path
