"""#107: one reader for job descriptions. The feeds are read from a saved answer
of each site; nothing here goes to the network."""
import json
import pathlib

import pytest

from core import job_feeds, job_page, job_reader

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
FEEDS = {p.stem: json.loads(p.read_text()) for p in sorted((FIXTURES / "job_feeds").glob("*.json"))}
NOT_JOBS = json.loads((FIXTURES / "job_pages.json").read_text())
# What each saved posting must have: its title, and words from well into it.
EXPECT = {
    "greenhouse": ("Mobile Product Engineer", "Proton"),
    "lever": ("Associate Product Manager, Deploy Models", "compensation package"),
    "ashby": ("Full Stack Software Engineer, New Grad - Quora (Remote)", "Quora"),
    "smartrecruiters": ("Data Wrangler", "Qualifications"),
    "workable": ("Junior AI/ML Engineer", "Paid Holidays"),
    "eightfold": ("Microprocessor Silicon Validation and Optimization Engineer", "Qualcomm"),
    "oracle": ("Software Engineer", "experience"),
    "workday": ("Test Engineer I (Onsite)", "Qualifications"),
}
JOB = """Backend Engineer
New York, NY

About the role
We are looking for a backend engineer to build and maintain the services behind our payments product. You will design APIs,
review code and collaborate with the platform team on reliability.

Qualifications
- Bachelor's degree in computer science or equivalent
- 2+ years of experience with Python and SQL
- Strong communication skills

Benefits
Salary range $120,000 to $150,000. We are an equal opportunity employer, and all qualified applicants will be considered.
""" + "You will work on real problems with people who care about them, and own what you build from design to production. " * 6


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **kw):
        raise AssertionError("a test tried to use the network")
    monkeypatch.setattr(job_feeds.requests, "get", refuse)
    for state in (job_feeds._last_request, job_feeds._blocked_until, job_feeds._kept, job_feeds._recent):
        state.clear()


def answer_with(monkeypatch, doc):
    asked = []
    monkeypatch.setattr(job_feeds, "get_json", lambda url, keep=False: asked.append(url) or doc)
    return asked


@pytest.mark.parametrize("site", EXPECT)
def test_each_sites_feed_is_found_from_the_link_and_read(monkeypatch, site):
    saved = FEEDS[site]
    asked = answer_with(monkeypatch, saved["answer"])
    posting = job_feeds.fetch(saved["url"])
    title, words = EXPECT[site]
    assert asked == [saved["request"]]
    assert posting.title == title and words in posting.text
    assert len(posting.text) > 2000 and "<" not in posting.text and "&nbsp;" not in posting.text
    assert job_page.problem(posting.text) is None


def test_smartrecruiters_has_every_section_not_just_the_first(monkeypatch):
    answer_with(monkeypatch, FEEDS["smartrecruiters"]["answer"])
    text = job_feeds.fetch(FEEDS["smartrecruiters"]["url"]).text
    assert text.index("Company Description") < text.index("Job Description") < text.index("Qualifications")


@pytest.mark.parametrize("url, request_url", [
    ("https://jobs.lever.co/acme/1234-ab/apply?utm_source=x", "https://api.lever.co/v0/postings/acme/1234-ab"),
    ("https://jobs.eu.lever.co/acme/1234-ab", "https://api.eu.lever.co/v0/postings/acme/1234-ab"),
    ("https://boards.greenhouse.io/acme/jobs/55?gh_src=1", "https://boards-api.greenhouse.io/v1/boards/acme/jobs/55"),
    ("https://job-boards.greenhouse.io/embed/job_app?for=acme&token=55", "https://boards-api.greenhouse.io/v1/boards/acme/jobs/55"),
    ("https://apply.workable.com/j/ABC123/apply/", "https://apply.workable.com/api/v2/jobs/ABC123"),
    ("https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/New-York/Engineer_R1/apply/autofillWithResume", "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/job/New-York/Engineer_R1"),
    ("https://wd5.myworkdaysite.com/recruiting/acme/External/job/NY/Engineer_R1", "https://wd5.myworkdaysite.com/wday/cxs/acme/External/job/NY/Engineer_R1"),
    ("https://apply.careers.microsoft.com/careers/job/1970393556649786", "https://apply.careers.microsoft.com/api/pcsx/position_details?position_id=1970393556649786&domain=microsoft.com"),
    ("https://jobs.smartrecruiters.com/Acme/744000156421724-data-wrangler", "https://api.smartrecruiters.com/v1/companies/Acme/postings/744000156421724"),
])
def test_links_of_every_shape(monkeypatch, url, request_url):
    asked = answer_with(monkeypatch, {})
    with pytest.raises(job_feeds.FeedError):
        job_feeds.fetch(url)
    assert asked == [request_url]


def test_a_greenhouse_job_inside_a_companys_own_site(monkeypatch):
    frame = '<iframe src="https://job-boards.greenhouse.io/embed/job_app?for=databricks&amp;validityToken=x&amp;token=8635225002"></iframe>'
    script = '<script src="https://boards.greenhouse.io/embed/job_board/js?for=aqr"></script>'
    asked = answer_with(monkeypatch, {"title": "SWE", "content": "<p>" + JOB + "</p>"})
    assert job_feeds.find("https://careers.aqr.com/jobs?gh_jid=81") is None            # needs the page
    assert job_feeds.fetch("https://careers.aqr.com/jobs?gh_jid=81", script).title == "SWE"
    assert job_feeds.fetch("https://www.databricks.com/company/careers/x/swe-8635225002", frame).feed == "Greenhouse"
    assert asked == ["https://boards-api.greenhouse.io/v1/boards/aqr/jobs/81", "https://boards-api.greenhouse.io/v1/boards/databricks/jobs/8635225002"]


@pytest.mark.parametrize("url", ["", None, "https://careers.acme.com/1", "https://jobs.lever.co/acme", "https://boards.greenhouse.io/acme", "https://[bad",
                                 "https://www.linkedin.com/jobs/view/1", "https://acme.wd5.myworkdayjobs.com/Careers"])
def test_links_with_no_feed(url):
    assert job_feeds.find(url) is None
    with pytest.raises(job_feeds.FeedError, match="no feed"):
        job_feeds.fetch(url)


def test_a_feed_that_changed_shape_is_an_error_not_a_crash(monkeypatch):
    for doc in ({"jobPostingInfo": "x"}, {"jobPostingInfo": None}, [], None):
        answer_with(monkeypatch, doc)
        with pytest.raises(job_feeds.FeedError):
            job_feeds.fetch("https://acme.wd5.myworkdayjobs.com/Careers/job/NY/Engineer_R1")


class Answer:
    def __init__(self, status, doc=None):
        self.status_code, self.doc = status, doc

    def json(self):
        return self.doc


def test_too_many_requests_stops_asking_that_site_only(monkeypatch):
    asked = []

    def get(url, **kw):
        asked.append(url)
        return Answer(429) if "workday" in url else Answer(200, {"ok": 1})
    monkeypatch.setattr(job_feeds.requests, "get", get)
    monkeypatch.setattr(job_feeds.time, "sleep", lambda s: None)
    for host in ("a.wd1.myworkdayjobs.com", "b.wd5.myworkdayjobs.com"):      # every company on Workday
        with pytest.raises(job_feeds.FeedError, match="rate limited"):
            job_feeds.get_json(f"https://{host}/x")
    assert job_feeds.get_json("https://api.lever.co/x") == {"ok": 1}
    assert asked == ["https://a.wd1.myworkdayjobs.com/x", "https://api.lever.co/x"]


def test_workday_is_asked_a_set_number_of_times_an_hour(monkeypatch):
    asked = []
    monkeypatch.setattr(job_feeds.time, "sleep", lambda s: None)
    monkeypatch.setattr(job_feeds.requests, "get", lambda url, **kw: asked.append(url) or Answer(200, {}))
    for n in range(20):
        job_feeds.get_json(f"https://c{n}.wd1.myworkdayjobs.com/x")
    with pytest.raises(job_feeds.FeedError, match="rate limited by us"):
        job_feeds.get_json("https://other.wd1.myworkdayjobs.com/x")
    assert len(asked) == 20
    job_feeds._recent["myworkdayjobs.com"] = [t - 3601 for t in job_feeds._recent["myworkdayjobs.com"]]
    assert job_feeds.get_json("https://other.wd1.myworkdayjobs.com/x") == {}


def test_requests_to_a_site_are_paced_and_a_board_is_asked_for_once(monkeypatch):
    slept, asked = [], []
    monkeypatch.setattr(job_feeds.time, "sleep", slept.append)
    monkeypatch.setattr(job_feeds.requests, "get", lambda url, **kw: asked.append(url) or Answer(200, {}))
    job_feeds.get_json("https://api.lever.co/1")
    job_feeds.get_json("https://api.lever.co/2")
    assert len(slept) == 1 and 0 < slept[0] <= job_feeds.PAUSE_S
    for _ in range(3):
        job_feeds.get_json("https://api.ashbyhq.com/board", keep=True)
    assert asked.count("https://api.ashbyhq.com/board") == 1


# --- the page ---------------------------------------------------------------------

@pytest.mark.parametrize("what", NOT_JOBS)
def test_what_is_not_a_description(what):
    reason = job_page.problem(NOT_JOBS[what])
    assert reason, what
    if "form" in what:
        assert reason == "an application form"
    if "closed" in what:
        assert reason == "the posting is closed"


def test_a_job_is_a_description_even_if_it_mentions_closing():
    assert job_page.problem(JOB) is None
    assert job_page.problem("Applications are accepted until the requisition is closed.\n" + JOB) is None
    assert job_page.problem("The application window will be open until at least November 27th, 2026.\n" + JOB) is None


PAGE = """<html><head><title>Backend Engineer</title></head><body>
<nav><a href="/">Home</a><a href="/jobs">All jobs</a><a href="/about">About us</a></nav>
<main><h1>Backend Engineer</h1>%s
<h2>Apply for this job</h2><form><label>First Name</label><input value="Omkar"><label>Last Name</label><input><label>Resume/CV</label></form>
<h2>Similar jobs</h2><ul><li><a href="/2">Frontend Engineer</a></li><li><a href="/3">Data Engineer</a></li></ul></main>
<footer>Privacy policy. Cookie settings.</footer></body></html>""" % "".join(f"<p>{line}</p>" for line in JOB.splitlines() if line)
MAIN = "Back to jobs\nBackend Engineer\n" + JOB + "\nApply for this job\nFirst Name*\nLast Name*\nEmail*\nResume/CV*\nAttach\nSimilar jobs\nFrontend Engineer\nData Engineer"


@pytest.mark.parametrize("html, main", [(PAGE, MAIN), ("", MAIN), (PAGE, "")])
def test_the_pages_text_is_the_job_without_the_form_or_other_jobs(html, main):
    text = job_page.text_of(html, main, "Backend Engineer | Acme Careers")
    assert text.startswith("Backend Engineer") and "2+ years of experience" in text and "equal opportunity" in text
    for extra in ("First Name", "Frontend Engineer", "All jobs", "Cookie", "Back to jobs"):
        assert extra not in text
    assert job_page.problem(text) is None


def test_the_main_area_wins_when_trafilatura_drops_a_section(monkeypatch):
    monkeypatch.setattr(job_page, "_trafilatura", lambda html: JOB[:500])
    assert "equal opportunity" in job_page.text_of("<p>", MAIN, "Backend Engineer")


# --- the two together ---------------------------------------------------------------

LEVER = "https://jobs.lever.co/acme/12345678-aaaa/apply"


def feed_says(monkeypatch, result):
    def fetch(url, html=""):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(job_feeds, "fetch", fetch)


def test_the_feed_comes_first(monkeypatch):
    feed_says(monkeypatch, job_feeds.Posting("Lever", "Backend Engineer", "NY", "", JOB))
    reading = job_reader.from_feed(LEVER)
    assert reading.text == JOB and reading.source == "Lever feed" and reading.title == "Backend Engineer"


def test_then_the_page_and_never_a_form(monkeypatch):
    feed_says(monkeypatch, job_feeds.FeedError("answered 500"))
    failed = job_reader.from_feed(LEVER)
    assert failed.text is None and failed.why_not == "feed: answered 500"
    page = job_reader.from_page("https://careers.acme.com/1", PAGE, MAIN, "Backend Engineer", failed)
    assert page.source == "page" and "2+ years" in page.text
    form = job_reader.from_page("https://careers.acme.com/1", "", NOT_JOBS["a Lever application form"], "", job_reader.Reading())
    assert form.text is None and form.why_not == "page: an application form"


@pytest.mark.parametrize("url, page", [
    ("https://jobs.lever.co/acme/12345678-aaaa/apply?x=1", "https://jobs.lever.co/acme/12345678-aaaa?x=1"),
    ("https://jobs.ashbyhq.com/acme/1/application?embed=true", "https://jobs.ashbyhq.com/acme/1?embed=true"),
    ("https://acme.applytojob.com/apply/abc/Engineer", "https://acme.applytojob.com/apply/abc/Engineer"),
    ("https://careers.acme.com/jobs/1/apply", "https://careers.acme.com/jobs/1/apply"),                        # unknown site: as it is
    ("https://careers-acme.icims.com/jobs/10/job?mobile=true", "https://careers-acme.icims.com/jobs/10/job?mobile=true&in_iframe=1"),
])
def test_the_posting_is_opened_not_its_form(url, page):
    assert job_reader.page_url(url) == page


@pytest.mark.parametrize("url, final, gone", [
    ("https://boards.greenhouse.io/acme/jobs/5275431007", "https://careers.acme.com/open-roles", True),
    ("https://boards.greenhouse.io/acme/jobs/5275431007", "https://careers.acme.com/role?gh_jid=5275431007", False),
    ("https://acme.com/careers/backend-engineer", "https://acme.com/careers", False),      # nothing in the link to look for
])
def test_a_link_that_now_goes_to_the_list_of_jobs(url, final, gone):
    assert job_reader.moved_on(url, final) is gone
