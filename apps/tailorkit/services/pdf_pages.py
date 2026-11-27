"""A tailored resume's PDF as page images, for the viewer (Open PDF). Rendered
with pypdfium2 (installed with pdfplumber) and cached next to the PDF as
resume-page-<n>.png, redone whenever the PDF is newer."""
import os

import pypdfium2 as pdfium

SCALE = 2  # 144 dpi: sharp on a phone, a few hundred KB


def count(pdf_path):
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        return len(pdf)
    finally:
        pdf.close()


def image(pdf_path, number):
    """Path to page `number` (from 1) as a PNG, rendering it if needed."""
    out = os.path.join(os.path.dirname(pdf_path), f"resume-page-{number}.png")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(pdf_path):
        pdf = pdfium.PdfDocument(pdf_path)
        try:
            pdf[number - 1].render(scale=SCALE).to_pil().save(out + ".tmp", format="PNG", optimize=True)
        finally:
            pdf.close()
        os.replace(out + ".tmp", out)
    return out
