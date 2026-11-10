"""Structured resume -> .tex -> one PDF, via the pdflatex MacTeX installs.

Everything that reaches the template is escaped here first, so neither the
model nor a pasted job description can inject TeX commands. The only markup
that survives is **bold**, which becomes \\textbf{}.
"""
import os
import re
import subprocess
import unicodedata

from jinja2 import Environment, FileSystemLoader

import config

TEMPLATE_DIR = os.path.join(config.BASE_DIR, "templates", "latex")
COMPILE_TIMEOUT_S = 60

# Spacing presets, loosest first. Level 0 is the template exactly as your
# base resumes use it; the later ones are only a last resort when rewriting
# alone can't get the content onto one page.
LEVELS = [
    {"font_size": 11, "section_gap": -5, "item_opts": "[itemsep=-2pt, topsep=1pt]"},
    {"font_size": 11, "section_gap": -7, "item_opts": "[itemsep=-3pt, topsep=0pt]"},
    {"font_size": 10, "section_gap": -7, "item_opts": "[itemsep=-3pt, topsep=0pt]"},
]

_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
}
# Characters pdflatex can't set from plain UTF-8 input in this template.
_UNICODE = {
    "→": r"$\rightarrow$", "←": r"$\leftarrow$", "≥": r"$\geq$", "≤": r"$\leq$",
    "×": r"$\times$", "±": r"$\pm$", "≈": r"$\approx$", "•": r"$\bullet$",
    "…": "...", " ": " ", "​": "",
}
_SAFE_UNICODE = set("–—‘’“”éèêëáàâäíìîïóòôöúùûüñçÉÈÁÀÓÖÜÑÇ€£")


def _escape_char(ch):
    if ch in _ESCAPES:
        return _ESCAPES[ch]
    if ch in _UNICODE:
        return _UNICODE[ch]
    if unicodedata.category(ch) == "Cc":
        # Control characters (e.g. a garbled em dash coming out as U+0014)
        # stop pdflatex outright; a space is the safe stand-in.
        return " "
    if ord(ch) < 128 or ch in _SAFE_UNICODE:
        return ch
    # Anything else: its closest ASCII form, or nothing (pdflatex would
    # otherwise stop on "Unicode character not set up for use with LaTeX").
    return unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()


def escape(text):
    return "".join(_escape_char(ch) for ch in str(text or ""))


def tex(text):
    """Escape, then turn **bold** into \\textbf{}. An unpaired ** is dropped."""
    parts = str(text or "").split("**")
    if len(parts) % 2 == 0:  # odd number of markers - ignore the last one
        parts[-2:] = [parts[-2] + parts[-1]]
    return "".join(r"\textbf{" + escape(p) + "}" if i % 2 and p.strip() else escape(p) for i, p in enumerate(parts))


def plain(text):
    """For fields that are already bold/italic in the layout (names, titles)."""
    return escape(str(text or "").replace("**", ""))


def url(value):
    value = (value or "").strip()
    if not re.match(r"^(https?://|mailto:)", value):
        return None
    return value.replace("\\", "").replace("%", r"\%").replace("#", r"\#").replace("{", "").replace("}", "")


def _escaped(resume):
    r = resume
    return {
        "name": plain(r["name"]),
        "contact": [{"text": plain(c["text"]), "url": url(c.get("url"))} for c in r.get("contact") or []],
        "summary": tex(r.get("summary")),
        "education": [
            {k: plain(e.get(k)) for k in ("school", "location", "degree", "dates")} | {"details": tex(e.get("details"))}
            for e in r.get("education") or []
        ],
        "skills": [{"category": plain(g["category"]), "items": tex(g["items"])} for g in r.get("skills") or []],
        "experience": [
            {k: plain(j.get(k)) for k in ("title", "dates", "company", "location")} | {"bullets": [tex(b) for b in j.get("bullets") or []]}
            for j in r.get("experience") or []
        ],
        "projects": [
            {"name": plain(p["name"]), "tech": plain(p.get("tech")), "dates": plain(p.get("dates")),
             "url": url(p.get("url")), "bullets": [tex(b) for b in p.get("bullets") or []]}
            for p in r.get("projects") or []
        ],
        "section_order": [s for s in r.get("section_order") or [] if s in ("summary", "education", "skills", "experience", "projects")]
        or ["education", "skills", "experience", "projects"],
    }


_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    block_start_string="<%", block_end_string="%>",
    variable_start_string="<<", variable_end_string=">>",
    comment_start_string="<#", comment_end_string="#>",
    trim_blocks=True, lstrip_blocks=True, autoescape=False, keep_trailing_newline=True,
)


def render_tex(resume, level=0):
    """resume is a schema.Resume as a dict."""
    return _env.get_template("resume.tex").render(r=_escaped(resume), **LEVELS[level])


class LatexError(RuntimeError):
    pass


def compile_pdf(tex_source, out_dir, name="resume"):
    """Writes <name>.tex and <name>.pdf into out_dir. Returns the PDF path."""
    os.makedirs(out_dir, exist_ok=True)
    tex_path = os.path.join(out_dir, f"{name}.tex")
    with open(tex_path, "w", encoding="utf-8") as fh:
        fh.write(tex_source)
    try:
        proc = subprocess.run(
            [config.PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", f"{name}.tex"],
            cwd=out_dir, capture_output=True, text=True, timeout=COMPILE_TIMEOUT_S,
        )
    except FileNotFoundError:
        raise LatexError(f"pdflatex not found at {config.PDFLATEX} - install MacTeX or set PDFLATEX in .env")
    except subprocess.TimeoutExpired:
        raise LatexError("pdflatex took too long and was stopped")
    pdf_path = os.path.join(out_dir, f"{name}.pdf")
    if proc.returncode != 0 or not os.path.exists(pdf_path):
        errors = [line for line in proc.stdout.splitlines() if line.startswith("!")]
        raise LatexError("LaTeX failed: " + ("; ".join(errors[:3]) or proc.stdout[-500:]))
    for ext in ("aux", "log", "out"):
        try:
            os.remove(os.path.join(out_dir, f"{name}.{ext}"))
        except OSError:
            pass
    return pdf_path


def page_info(pdf_path):
    """(page count, text that spilled past page one)."""
    from pypdf import PdfReader

    pages = PdfReader(pdf_path).pages
    overflow = "\n".join((p.extract_text() or "") for p in pages[1:]).strip()
    return len(pages), overflow
