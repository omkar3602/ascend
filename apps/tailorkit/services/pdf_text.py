"""Read a base resume PDF back into text the model can work from.

Plain text extraction loses the bold keywords in the bullets, and those are
part of how the resume reads. So words come out with their font, and runs of
bold words are wrapped in **double asterisks** - the same markup the model
writes back and document.py turns into bold in the Word file.

A wide horizontal gap (a right-aligned date or location) becomes " || " so
the model can tell "Software Engineering Intern || Jan. 2024 - Jun. 2024"
apart from a title that happens to contain a date.
"""
import re

GAP_PT = 18  # space between words wider than this = a separate column
LINE_TOLERANCE_PT = 3


def _is_bold(fontname):
    name = (fontname or "").split("+")[-1].lower()
    return "bold" in name or "cmbx" in name or name.endswith("-bd") or "black" in name


def _line_text(words):
    parts, bold_open, last_x1 = [], False, None
    for w in words:
        gap = None if last_x1 is None else w["x0"] - last_x1
        # pdfplumber also splits a word where the font changes ("**30%**.");
        # no visible gap means no space.
        sep = "" if gap is None or gap < 1 else (" || " if gap > GAP_PT else " ")
        bold = _is_bold(w.get("fontname"))
        if bold and not bold_open:
            parts.append(sep + "**")
            bold_open = True
        elif not bold and bold_open:
            parts.append("**" + sep)
            bold_open = False
        else:
            parts.append(sep)
        parts.append(w["text"])
        last_x1 = w["x1"]
    if bold_open:
        parts.append("**")
    text = "".join(parts)
    # "**word** **word**" -> "**word word**"; "** ||" stays split.
    return re.sub(r"\*\* \*\*", " ", text)


def extract(path):
    """Returns (text, links) for every page: text with **bold** marked, links
    as the URIs found in the PDF (mailto:, LinkedIn, GitHub...)."""
    import pdfplumber

    lines, links = [], []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(extra_attrs=["fontname"], use_text_flow=False, keep_blank_chars=False)
            rows = []
            for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
                if rows and abs(rows[-1][0] - w["top"]) <= LINE_TOLERANCE_PT:
                    rows[-1][1].append(w)
                else:
                    rows.append((w["top"], [w]))
            for _, row in rows:
                lines.append(_line_text(sorted(row, key=lambda w: w["x0"])))
            links += [h["uri"] for h in page.hyperlinks if h.get("uri")]
    return "\n".join(lines), list(dict.fromkeys(links))
