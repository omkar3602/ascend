import io

from openpyxl import Workbook

from apps.leadpursuit.services import import_sheet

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
    assert groups[0].contacts[0] == {"name": "Jane Doe", "email": "jane@stripe.com", "linkedin": "", "title": ""}


def test_header_aliases_and_missing_required_column():
    parsed = import_sheet.parse_csv_text("Employer;E-mail;Link;Position\nAcme;a@acme.com;https://acme.com/j;Backend Dev\n")
    assert not parsed.errors and parsed.good_rows[0].title == "Backend Dev" and parsed.good_rows[0].url == "https://acme.com/j"
    parsed = import_sheet.parse_csv_text("Name,Email\nJane,jane@acme.com\n")
    assert parsed.errors and "company" in parsed.errors[0]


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


def test_rows_without_email_are_kept_and_linkedin_is_read():
    parsed = import_sheet.parse_csv_text(
        "Company,Recruiter name,Recruiter email,Recruiter LinkedIn,Job link\n"
        "Acme,Jane Doe,,http://www.linkedin.com/in/jane/?x=1,https://acme.com/j\n"
        "Acme,Jane Doe,jane@acme.com,,https://acme.com/j\n"
        "Acme,Sam,,,https://acme.com/j\n"
        "Beta,,,,https://beta.com/j\n"
        "Gamma,Bo,,https://example.com/bo,\n"
        "Delta,Al,bad,,\n")
    assert not parsed.errors and parsed.columns["linkedin"] == "Recruiter LinkedIn"
    assert [r.line for r in parsed.bad_rows] == [6, 7]
    assert "LinkedIn" in parsed.bad_rows[0].problems[0] and "invalid email" in parsed.bad_rows[1].problems[0]
    groups = import_sheet.group_rows(parsed.rows)
    assert [(g.company, len(g.contacts)) for g in groups] == [("Acme", 2), ("Beta", 0)]  # no-person row = company only
    jane = groups[0].contacts[0]
    assert jane["email"] == "jane@acme.com" and jane["linkedin"] == "https://www.linkedin.com/in/jane"  # merged into one person


SHEET = """Contacted,#,Company,Posting,Contact,Role,Email,LinkedIn
,1,Bedrock Robotics,Data Scientist,Scott Purcell,Head of TA,scott@bedrock.com,https://www.linkedin.com/search/results/people/?keywords=Scott%20Purcell%20Bedrock%20Robotics
,2,Sylvan Labs,"Founding Engineer, Platform & Data",Shangyan Li,Co-Founder & CTO,,https://www.linkedin.com/search/results/people/?keywords=Shangyan%20Li
,3,Clark,Forward Deployed Engineer,None found,,,
"""


def test_posting_column_of_role_names_is_the_opening_title_and_role_is_the_persons_title():
    parsed = import_sheet.parse_csv_text(SHEET)
    assert not parsed.errors and not parsed.bad_rows
    assert parsed.columns["title"] == "Posting" and parsed.columns["person_title"] == "Role" and "url" not in parsed.columns
    a, b, c = parsed.good_rows
    assert (a.url, a.title, a.person_title, a.email) == ("", "Data Scientist", "Head of TA", "scott@bedrock.com")
    assert a.linkedin == "https://www.linkedin.com/search/results/people/?keywords=Scott%20Purcell%20Bedrock%20Robotics"
    assert c.name == "" and c.linkedin == ""                      # "None found" is a blank, not a person called None found
    groups = import_sheet.group_rows(parsed.rows)
    assert [(g.company, g.title, g.url, len(g.contacts)) for g in groups] == [
        ("Bedrock Robotics", "Data Scientist", "", 1), ("Sylvan Labs", "Founding Engineer, Platform & Data", "", 1),
        ("Clark", "Forward Deployed Engineer", "", 0)]
    assert groups[0].contacts[0]["title"] == "Head of TA"


def test_real_links_still_read_as_links_and_role_stays_the_opening_title():
    parsed = import_sheet.parse_csv_text("Company,Posting,Role\nAcme,https://acme.com/j/1,Backend Dev\n")
    r = parsed.good_rows[0]
    assert (r.url, r.title, r.person_title) == ("https://acme.com/j/1", "Backend Dev", "")


def test_explicit_opening_title_and_recruiter_title_columns():
    parsed = import_sheet.parse_csv_text(
        "Company,Opening title,Opening link,Recruiter name,Recruiter title,Recruiter email\n"
        "Acme,Data Scientist,https://acme.com/j/1,Jane Doe,Head of TA,jane@acme.com\n"
        "Beta,Backend Engineer,,Sam Roe,Recruiter,\n")
    assert parsed.columns == {"company": "Company", "title": "Opening title", "url": "Opening link", "name": "Recruiter name",
                              "person_title": "Recruiter title", "email": "Recruiter email"}
    a, b = parsed.good_rows
    assert (a.title, a.url, a.person_title) == ("Data Scientist", "https://acme.com/j/1", "Head of TA")
    assert (b.title, b.url, b.person_title, b.email) == ("Backend Engineer", "", "Recruiter", "")
    groups = import_sheet.group_rows(parsed.rows)
    assert groups[1].title == "Backend Engineer" and groups[1].contacts[0]["title"] == "Recruiter"
