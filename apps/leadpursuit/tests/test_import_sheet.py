import io

from openpyxl import Workbook

from services import import_sheet

CSV = """Company,Opening link,Recruiter name,Recruiter email
Stripe,https://stripe.com/jobs/1,Jane Doe,Jane@Stripe.com
Stripe,stripe.com/jobs/1,Sam Roe,sam@stripe.com
Stripe,https://stripe.com/jobs/1,Dup Person,jane@stripe.com
Datadog,,Priya N,priya@datadoghq.com
,https://x.com/1,No Company,x@x.com
Acme,https://acme.com/1,Bad Email,not-an-email
"""


def test_csv_parsing_normalizes_and_flags_rows():
    parsed = import_sheet.parse_csv_text(CSV)
    assert not parsed.errors
    assert parsed.columns == {"company": "Company", "url": "Opening link", "name": "Recruiter name", "email": "Recruiter email"}
    good, bad = parsed.good_rows, parsed.bad_rows
    assert [r.email for r in good] == ["jane@stripe.com", "sam@stripe.com", "jane@stripe.com", "priya@datadoghq.com"]
    assert good[1].url == "https://stripe.com/jobs/1"          # scheme added
    assert [(r.line, r.problems[0]) for r in bad] == [(6, "no company"), (7, "invalid email 'not-an-email'")]


def test_grouping_by_company_and_link_dedupes_emails():
    groups = import_sheet.group_rows(import_sheet.parse_csv_text(CSV).rows)
    assert [(g.company, g.url, len(g.contacts)) for g in groups] == [
        ("Stripe", "https://stripe.com/jobs/1", 2),
        ("Datadog", "", 1),
    ]
    assert groups[0].contacts[0] == {"name": "Jane Doe", "email": "jane@stripe.com"}


def test_header_aliases_and_missing_required_column():
    parsed = import_sheet.parse_csv_text("Employer;E-mail;Link;Position\nAcme;a@acme.com;https://acme.com/j;Backend Dev\n")
    assert not parsed.errors and parsed.good_rows[0].title == "Backend Dev" and parsed.good_rows[0].url == "https://acme.com/j"
    parsed = import_sheet.parse_csv_text("Company,Name\nAcme,Jane\n")
    assert parsed.errors and "email" in parsed.errors[0]


def test_xlsx_parsing():
    wb = Workbook(); ws = wb.active
    ws.append(["Company Name", "Job URL", "Recruiter", "Email"])
    ws.append(["Stripe", "https://stripe.com/jobs/2", "Jane Doe", "jane@stripe.com"])
    ws.append([None, None, None, None])
    buf = io.BytesIO(); wb.save(buf)
    parsed = import_sheet.parse_upload("recruiters.xlsx", buf.getvalue())
    assert not parsed.errors and len(parsed.rows) == 1 and parsed.rows[0].company == "Stripe"
    assert import_sheet.parse_upload("old.xls", b"").errors


def test_unrecognized_url_header_is_still_used_when_the_column_looks_like_links():
    """The bug this guards against: a sheet with a link column titled
    something we've never added to HEADER_ALIASES used to silently produce
    general outreach for every row instead of erroring or asking."""
    csv_text = (
        "Company,Job Posting Weblink,Recruiter,Email\n"
        "Stripe,https://stripe.com/jobs/1,Jane Doe,jane@stripe.com\n"
        "Stripe,https://stripe.com/jobs/1,Sam Roe,sam@stripe.com\n"
    )
    parsed = import_sheet.parse_csv_text(csv_text)
    assert not parsed.errors
    assert parsed.columns["url"].startswith('"Job Posting Weblink"')
    assert all(r.url == "https://stripe.com/jobs/1" for r in parsed.good_rows)


def test_url_guessing_ignores_a_column_that_isnt_mostly_links():
    csv_text = (
        "Company,Notes,Recruiter,Email\n"
        "Stripe,Met at a career fair,Jane Doe,jane@stripe.com\n"
        "Stripe,Referred by a friend,Sam Roe,sam@stripe.com\n"
    )
    parsed = import_sheet.parse_csv_text(csv_text)
    assert not parsed.errors
    assert "url" not in parsed.columns
    assert all(r.url == "" for r in parsed.good_rows)


def test_url_guessing_never_overrides_a_column_already_matched_by_name():
    csv_text = (
        "Company,Opening link,Notes,Recruiter,Email\n"
        "Stripe,https://stripe.com/jobs/1,https://not-the-link.example,Jane Doe,jane@stripe.com\n"
    )
    parsed = import_sheet.parse_csv_text(csv_text)
    assert parsed.columns["url"] == "Opening link"
    assert parsed.good_rows[0].url == "https://stripe.com/jobs/1"


def test_split_name():
    assert import_sheet.split_name("Jane Doe") == ("Jane", "Doe")
    assert import_sheet.split_name("Priya") == ("Priya", "")
    assert import_sheet.split_name("Mary Ann van der Berg") == ("Mary", "Ann van der Berg")
    assert import_sheet.split_name("") == ("", "")
