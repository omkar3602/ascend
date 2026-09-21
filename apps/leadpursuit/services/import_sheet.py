"""Parse a spreadsheet of recruiters into draft-batch groups.

Accepts .xlsx (openpyxl) or .csv / pasted CSV text. Columns are matched by
header name, loosely: "Opening link", "Job URL", "link" all mean the URL.
If no header matches, an unrecognized column whose values look like links
is used anyway (see _guess_url_column) - a header we've never seen before
isn't a good reason to silently draft general outreach for every row when
the link was right there. Each row is one recruiter; rows are then grouped
by (company, opening URL) so a batch gets one opening, one tailored resume,
one email, N recipients.
"""
import csv
import io
import re
from dataclasses import dataclass, field

HEADER_ALIASES = {
    "url": {"opening link", "opening url", "job link", "job url", "link", "url", "posting",
            "posting url", "posting link", "job posting", "job posting url", "job posting link",
            "job", "application link", "application url", "apply link", "apply url", "role link",
            "role url", "listing", "listing url", "listing link", "req link", "req url", "job req link"},
    "company": {"company", "company name", "employer", "organization", "org"},
    "name": {"recruiter name", "recruiter", "name", "contact", "contact name", "full name",
             "recruiter names"},
    "email": {"recruiter email", "recruiter emails", "email", "emails", "email address",
              "contact email", "e-mail", "e mail"},
    "title": {"role", "job title", "title", "position", "opening", "role title"},
}
REQUIRED = ("company", "email")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# If no header matches the "url" aliases above, fall back to sniffing an
# unmatched column's actual values - a sheet with a column literally titled
# "Job Posting" or something we've never seen isn't a reason to silently
# fall back to general outreach when the values themselves are obviously
# links. See _guess_url_column().
URL_LIKE_RE = re.compile(r"^https?://|^www\.|\.[a-z]{2,}/", re.I)


@dataclass
class Row:
    line: int
    company: str = ""
    url: str = ""
    name: str = ""
    email: str = ""
    title: str = ""
    problems: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems


@dataclass
class Group:
    company: str
    url: str
    title: str
    contacts: list  # [{"name", "email"}]


@dataclass
class ParsedSheet:
    columns: dict          # canonical -> header text actually matched
    rows: list             # all Row objects, good and bad
    errors: list           # sheet-level problems (missing required column...)

    @property
    def good_rows(self):
        return [r for r in self.rows if r.ok]

    @property
    def bad_rows(self):
        return [r for r in self.rows if not r.ok]


def _norm_header(text):
    return re.sub(r"[\s_\-]+", " ", str(text or "").strip().lower())


def match_columns(headers, sample_rows=None):
    """Map canonical field -> column index. Unknown headers are ignored,
    except that a missing "url" column is guessed from cell contents (see
    _guess_url_column) when sample_rows is given."""
    mapping, used = {}, {}
    for idx, header in enumerate(headers):
        key = _norm_header(header)
        if not key:
            continue
        for canonical, aliases in HEADER_ALIASES.items():
            if canonical not in mapping and key in aliases:
                mapping[canonical] = idx
                used[canonical] = str(header).strip()
                break
    if "url" not in mapping and sample_rows:
        idx = _guess_url_column(headers, sample_rows, taken=set(mapping.values()))
        if idx is not None:
            mapping["url"] = idx
            label = str(headers[idx]).strip() if idx < len(headers) and headers[idx] else f"column {idx + 1}"
            used["url"] = f'"{label}" (guessed from links in it)'
    return mapping, used


def _guess_url_column(headers, sample_rows, taken):
    """A header we don't recognize is not proof the column isn't the
    opening link - only that we've never seen that exact wording. If most
    of an unmatched column's values look like URLs, use it rather than
    silently drafting general outreach for every row."""
    best_idx, best_hits = None, 0
    for idx in range(len(headers)):
        if idx in taken:
            continue
        values = [str(row[idx]).strip() for row in sample_rows if idx < len(row) and row[idx]]
        if not values:
            continue
        hits = sum(1 for v in values if URL_LIKE_RE.search(v))
        if hits and hits >= max(1, len(values) // 2) and hits > best_hits:
            best_idx, best_hits = idx, hits
    return best_idx


def _clean_url(raw):
    url = str(raw or "").strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


def _rows_from_table(table):
    """table: list of lists (first row = headers)."""
    if not table:
        return ParsedSheet({}, [], ["The sheet is empty."])
    headers = table[0]
    mapping, used = match_columns(headers, sample_rows=table[1:])
    errors = [f"No column for {canonical!r} (looked for e.g. {sorted(HEADER_ALIASES[canonical])[0]!r})"
              for canonical in REQUIRED if canonical not in mapping]
    if errors:
        return ParsedSheet(used, [], errors)

    def cell(values, canonical):
        idx = mapping.get(canonical)
        if idx is None or idx >= len(values):
            return ""
        value = values[idx]
        return "" if value is None else str(value).strip()

    rows = []
    for line, values in enumerate(table[1:], start=2):
        if not any(str(v or "").strip() for v in values):
            continue
        row = Row(
            line=line,
            company=cell(values, "company"),
            url=_clean_url(cell(values, "url")),
            name=re.sub(r"\s+", " ", cell(values, "name")),
            email=cell(values, "email").lower(),
            title=cell(values, "title"),
        )
        if not row.company:
            row.problems.append("no company")
        if not row.email:
            row.problems.append("no email")
        elif not EMAIL_RE.match(row.email):
            row.problems.append(f"invalid email {row.email!r}")
        rows.append(row)
    return ParsedSheet(used, rows, [])


def parse_csv_text(text):
    text = (text or "").lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    return _rows_from_table([list(r) for r in reader])


def parse_xlsx_bytes(data):
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    table = [[c for c in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    return _rows_from_table(table)


def parse_upload(filename, data):
    name = (filename or "").lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        return parse_xlsx_bytes(data)
    if name.endswith(".xls"):
        return ParsedSheet({}, [], ["Old .xls format isn't supported - save as .xlsx or .csv."])
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return parse_csv_text(text)


def group_rows(rows):
    """Good rows -> Groups keyed on (company, url), recruiters de-duplicated
    on email within a group. Order of first appearance is kept."""
    groups, order = {}, []
    for row in rows:
        if not row.ok:
            continue
        key = (row.company.strip().lower(), row.url.lower())
        if key not in groups:
            groups[key] = Group(company=row.company.strip(), url=row.url, title=row.title, contacts=[])
            order.append(key)
        group = groups[key]
        if row.title and not group.title:
            group.title = row.title
        if any(c["email"] == row.email for c in group.contacts):
            continue
        group.contacts.append({"name": row.name, "email": row.email})
    return [groups[k] for k in order]


def split_name(full_name):
    parts = (full_name or "").strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])
