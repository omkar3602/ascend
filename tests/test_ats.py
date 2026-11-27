"""Phase 3: one ATS detector for the suite (core/ats.py)."""
from apps.autoapply.job_boards import job_board_name
from apps.leadpursuit.ats_boards import ats_name
from core.ats import board_name


def test_one_detector_for_both_apps():
    for url, label in [("https://boards.greenhouse.io/acme/jobs/1", "Greenhouse"),
                       ("https://acme.wd5.myworkdayjobs.com/en-US/x", "Workday"),
                       ("https://jobs.lever.co/acme/1", "Lever"),
                       ("https://acme.applytojob.com/apply/1", "JazzHR"),
                       ("https://ats.rippling.com/acme/jobs/1", "Rippling")]:
        assert board_name(url) == job_board_name(url) == ats_name(url) == label


def test_unknown_sites_and_blank_links():
    assert board_name("https://careers.acme.com/1") == job_board_name("https://careers.acme.com/1") == "Unknown"
    assert ats_name("https://careers.acme.com/1") == "Company site"
    assert board_name("") == ats_name(None) == "Unknown"
    assert board_name("http://[bad") == "Unknown"
    assert board_name("https://notgreenhouse.io/x") == "Unknown"  # a lookalike domain isn't the ATS
