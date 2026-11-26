"""Structured resume -> resume.docx (Word) -> resume.pdf (LibreOffice).

The .docx is the editable original and is what you download; the PDF is
converted from that same file, so the two always match. The layout copies
your base resume: Calibri (LibreOffice sets it in the metric-identical
Carlito), a centered 20pt name, uppercase section headings over a rule, and
dates/locations right-aligned on a tab stop.

Only plain text reaches the document - python-docx writes it as text, never
as markup - and the only formatting the model controls is **bold**.
"""
import os
import re
import subprocess
import threading
import unicodedata

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from apps.tailorkit import config

CONVERT_TIMEOUT_S = 120
FONT = "Calibri"
PAGE_W, PAGE_H = Pt(612), Pt(792)
MARGIN_X = Pt(43)
TEXT_W = Pt(612 - 2 * 43)

# Spacing presets, loosest first. Level 0 is your base resume's spacing; the
# later ones are only a last resort when rewriting alone can't get the
# content onto one page.
LEVELS = [
    {"body": 10, "small": 9.5, "heading": 11, "name": 20, "line": 12, "heading_before": 7.5, "heading_after": 0, "entry_before": 0, "margin_y": 36, "margin_top": 40},
    {"body": 10, "small": 9.5, "heading": 11, "name": 20, "line": 11.6, "heading_before": 5, "heading_after": 0, "entry_before": 0, "margin_y": 28, "margin_top": 30},
    {"body": 9.5, "small": 9, "heading": 10.5, "name": 18, "line": 11.2, "heading_before": 4, "heading_after": 0, "entry_before": 0, "margin_y": 24, "margin_top": 24},
]

_lo_lock = threading.Lock()  # one LibreOffice at a time - they share a profile


class RenderError(RuntimeError):
    pass


# --- text helpers ------------------------------------------------------------

def clean(text):
    """Text Word can store: no control characters (XML forbids most of them)."""
    out = []
    for ch in str(text or ""):
        if ch in "\t\n":
            out.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cs") or ch in "￾￿":
            out.append(" ")
        else:
            out.append(ch)
    return re.sub(r" {2,}", " ", "".join(out)).strip()


def plain(text):
    return clean(str(text or "").replace("**", ""))


def bold_parts(text):
    """[(text, is_bold)] from **bold** markup. An unpaired ** is dropped."""
    parts = clean(text).split("**")
    if len(parts) % 2 == 0:
        parts[-2:] = [parts[-2] + parts[-1]]
    return [(p, bool(i % 2)) for i, p in enumerate(parts) if p]


def url(value):
    value = (value or "").strip()
    return value if re.match(r"^(https?://|mailto:)[^\s<>\"]+$", value) else None


def _split_dates(dates):
    m = re.match(r"^\s*(.+?)\s+[–—-]\s+(.+?)\s*$", dates or "")
    return (m.group(1), m.group(2)) if m else (None, None)


def group_jobs(experience):
    """Consecutive jobs at the same company become one block: the company
    once (bold, with the overall dates), then each role under it."""
    groups = []
    for job in experience:
        key = plain(job.get("company")).lower()
        if groups and key and groups[-1]["key"] == key:
            groups[-1]["roles"].append(job)
        else:
            groups.append({"key": key, "roles": [job]})
    for g in groups:
        roles = g["roles"]
        if len(roles) > 1:
            first_start, _ = _split_dates(roles[-1].get("dates"))
            _, last_end = _split_dates(roles[0].get("dates"))
            g["dates"] = f"{first_start} – {last_end}" if first_start and last_end else plain(roles[0].get("dates"))
    return groups


# --- docx building -------------------------------------------------------------

class _Doc:
    def __init__(self, lv):
        self.lv = lv
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = PAGE_W, PAGE_H
        sec.left_margin = sec.right_margin = MARGIN_X
        sec.top_margin, sec.bottom_margin = Pt(lv["margin_top"]), Pt(lv["margin_y"])
        sec.header_distance = sec.footer_distance = Pt(0)
        normal = self.doc.styles["Normal"]
        normal.font.name = FONT
        normal.font.size = Pt(lv["body"])
        rpr = normal.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.append(fonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            fonts.set(qn(attr), FONT)
        pf = normal.paragraph_format
        pf.space_before = pf.space_after = Pt(0)
        pf.line_spacing = 1.0
        bullet = self.doc.styles["List Bullet"]
        bullet.font.name = FONT
        bullet.font.size = Pt(lv["body"])

    def para(self, align=None, before=0, right_tab=False, keep_next=False, exact=True):
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(before), Pt(0)
        if exact:  # your base resume sets body lines exactly 12pt apart
            pf.line_spacing = Pt(self.lv["line"])
        if align is not None:
            p.alignment = align
        if right_tab:
            pf.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT)
        if keep_next:
            pf.keep_with_next = True
        return p

    def run(self, p, text, size=None, bold=False, italic=False):
        r = p.add_run(text)
        r.font.size = Pt(size or self.lv["body"])
        r.bold, r.italic = bold or None, italic or None
        return r

    def rich(self, p, text, size=None, italic=False):
        for part, is_bold in bold_parts(text):
            self.run(p, part, size=size, bold=is_bold, italic=italic)

    def link(self, p, text, target, size=None, underline=True, italic=False):
        r_id = p.part.relate_to(target, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), r_id)
        r = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), str(int(round((size or self.lv["body"]) * 2))))
        rpr.append(sz)
        if underline:
            u = OxmlElement("w:u")
            u.set(qn("w:val"), "single")
            rpr.append(u)
        if italic:
            rpr.append(OxmlElement("w:i"))
        r.append(rpr)
        t = OxmlElement("w:t")
        t.text = text
        t.set(qn("xml:space"), "preserve")
        r.append(t)
        h.append(r)
        p._p.append(h)

    def heading(self, text):
        p = self.para(before=self.lv["heading_before"], keep_next=True, exact=False)
        self.run(p, text.upper(), size=self.lv["heading"], bold=True)
        ppr = p._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "000000")):
            bottom.set(qn(f"w:{k}"), v)
        borders.append(bottom)
        ppr.append(borders)
        p.paragraph_format.space_after = Pt(self.lv["heading_after"])

    def two_sides(self, left, right, *, left_bold=False, left_italic=False, right_italic=False, size=None, before=0):
        p = self.para(before=before, right_tab=True, keep_next=True)
        if isinstance(left, list):
            for piece in left:
                piece(p)
        else:
            self.run(p, left, size=size, bold=left_bold, italic=left_italic)
        if right:
            self.run(p, "\t" + right, size=size, italic=right_italic)
        return p

    def bullets(self, items):
        for b in items:
            p = self.doc.add_paragraph(style="List Bullet")
            pf = p.paragraph_format
            pf.left_indent, pf.first_line_indent = Pt(18), Pt(-13)
            pf.space_before = pf.space_after = Pt(0)
            pf.line_spacing = Pt(self.lv["line"])
            self.rich(p, b)


def build_docx(resume, level=0):
    lv = LEVELS[level]
    d = _Doc(lv)
    r = resume

    p = d.para(align=WD_ALIGN_PARAGRAPH.CENTER, exact=False)
    p.paragraph_format.line_spacing = Pt(lv["name"] * 1.1)
    d.run(p, plain(r.get("name")), size=lv["name"], bold=True)
    p = d.para(align=WD_ALIGN_PARAGRAPH.CENTER)
    for i, c in enumerate(r.get("contact") or []):
        if i:
            d.run(p, " | ", size=lv["small"])
        target, text = url(c.get("url")), plain(c.get("text"))
        if target and target.startswith("http"):
            d.link(p, text, target, size=lv["small"])
        else:
            d.run(p, text, size=lv["small"])

    order = [s for s in r.get("section_order") or [] if s in ("summary", "education", "skills", "experience", "projects")] \
        or ["education", "skills", "experience", "projects"]
    for section in order:
        if section == "summary" and r.get("summary"):
            d.heading("Summary")
            d.rich(d.para(), r["summary"])
        elif section == "education" and r.get("education"):
            d.heading("Education")
            for e in r["education"]:
                d.two_sides(plain(e.get("school")), plain(e.get("location")), left_bold=True)
                degree = plain(e.get("degree"))
                details = plain(e.get("details"))
                d.two_sides(" | ".join(x for x in (degree, details) if x), plain(e.get("dates")),
                            left_italic=True, right_italic=True, size=lv["small"])
        elif section == "skills" and r.get("skills"):
            d.heading("Technical Skills")
            for g in r["skills"]:
                p = d.para()
                d.run(p, plain(g.get("category")) + ": ", bold=True)
                d.rich(p, g.get("items"))
        elif section == "experience" and r.get("experience"):
            d.heading("Experience")
            for g in group_jobs(r["experience"]):
                roles = g["roles"]
                if len(roles) == 1:
                    j = roles[0]
                    d.two_sides(plain(j.get("title")), plain(j.get("dates")), left_bold=True, before=lv["entry_before"])
                    d.two_sides(plain(j.get("company")), plain(j.get("location")),
                                left_italic=True, right_italic=True, size=lv["small"])
                    d.bullets(j.get("bullets") or [])
                else:
                    d.two_sides(plain(roles[0].get("company")), g["dates"], left_bold=True, before=lv["entry_before"])
                    for j in roles:
                        left = " | ".join(x for x in (plain(j.get("title")), plain(j.get("location"))) if x)
                        d.two_sides(left, plain(j.get("dates")), left_italic=True, right_italic=True, size=lv["small"])
                        d.bullets(j.get("bullets") or [])
        elif section == "projects" and r.get("projects"):
            d.heading("Projects")
            for proj in r["projects"]:
                pieces = [lambda p, n=plain(proj.get("name")): d.run(p, n, bold=True)]
                target = url(proj.get("url"))
                if target:
                    pieces += [lambda p: d.run(p, " | "), lambda p, t=target: d.link(p, "Link", t)]
                if proj.get("tech"):
                    pieces += [lambda p: d.run(p, " | "), lambda p, t=plain(proj["tech"]): d.run(p, t, italic=True)]
                d.two_sides(pieces, plain(proj.get("dates")), before=lv["entry_before"])
                d.bullets(proj.get("bullets") or [])
    return d.doc


def render_docx(resume, out_dir, level=0, name="resume"):
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.docx")
    build_docx(resume, level).save(path)
    return path


# --- PDF ---------------------------------------------------------------------------

def to_pdf(docx_path):
    """Convert with LibreOffice; the PDF lands beside the .docx."""
    soffice = config.SOFFICE
    if not os.path.exists(soffice):
        raise RenderError(f"LibreOffice not found at {soffice} - brew install --cask libreoffice, or set SOFFICE in .env")
    out_dir = os.path.dirname(os.path.abspath(docx_path))
    pdf_path = os.path.splitext(os.path.abspath(docx_path))[0] + ".pdf"
    profile = os.path.join(config.INSTANCE_DIR, ".libreoffice-profile")
    with _lo_lock:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        try:
            proc = subprocess.run(
                [soffice, f"-env:UserInstallation=file://{profile}", "--headless", "--norestore",
                 "--convert-to", "pdf", "--outdir", out_dir, docx_path],
                capture_output=True, text=True, timeout=CONVERT_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            raise RenderError("LibreOffice took too long to make the PDF and was stopped")
    if proc.returncode != 0 or not os.path.exists(pdf_path):
        raise RenderError("LibreOffice couldn't make the PDF: " + (proc.stderr or proc.stdout)[-400:])
    return pdf_path


def build(resume, out_dir, level=0, name="resume"):
    """Writes <name>.docx and <name>.pdf into out_dir. Returns the PDF path."""
    return to_pdf(render_docx(resume, out_dir, level, name))


def page_info(pdf_path):
    """(page count, text that spilled past page one)."""
    from pypdf import PdfReader

    pages = PdfReader(pdf_path).pages
    overflow = "\n".join((p.extract_text() or "") for p in pages[1:]).strip()
    return len(pages), overflow
