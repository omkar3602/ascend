from services import opening_fetch
from services.llm_schema import OpeningDetails


def test_unreadable_page_returns_found_false_without_calling_the_model(monkeypatch):
    monkeypatch.setattr(opening_fetch, "_fetch_text", lambda url: None)
    called = []
    monkeypatch.setattr(opening_fetch.llm, "complete_json", lambda *a, **kw: called.append(1))
    result = opening_fetch.fetch_opening("https://dead.example/job/1")
    assert result.found is False
    assert not called  # no point spending a call on a page we couldn't read


def test_shell_only_text_is_treated_as_unreadable():
    """A cookie banner + nav (what Workday's own HTML shell renders before
    its JS boots) is exactly the false positive the length floor exists to
    catch - it "fetched" fine but there's nothing to extract."""
    shell = "Skip to main content\nWe use cookies...\nAccept\nEnglish\nSign In\n© 2026 Workday, Inc."
    assert len(shell) < opening_fetch.SHELL_TEXT_CHARS


def test_readable_page_is_handed_to_the_model(monkeypatch):
    monkeypatch.setattr(opening_fetch, "_fetch_text", lambda url: "Backend Engineer at Acme. Remote. Requires Python. " * 20)
    seen = {}

    def fake_complete_json(system, prompt, schema_cls, **kw):
        seen["system"] = system
        seen["prompt"] = prompt
        seen["schema_cls"] = schema_cls
        return OpeningDetails(found=True, title="Backend Engineer", location="Remote", description="Requires Python.")

    monkeypatch.setattr(opening_fetch.llm, "complete_json", fake_complete_json)
    result = opening_fetch.fetch_opening("https://acme.example/jobs/1")
    assert result.found and result.title == "Backend Engineer"
    assert seen["schema_cls"] is OpeningDetails
    assert "https://acme.example/jobs/1" in seen["prompt"]
    assert "Requires Python" in seen["prompt"]


# --- Workday JSON path ------------------------------------------------------

def test_workday_json_url_parses_the_real_url_shape():
    url = "https://pros.wd5.myworkdayjobs.com/en-US/PROS_Careers/job/Software-Engineer-I_R3608"
    assert (
        opening_fetch.workday_json_url(url)
        == "https://pros.wd5.myworkdayjobs.com/wday/cxs/pros/PROS_Careers/job/Software-Engineer-I_R3608"
    )


def test_workday_json_url_handles_no_locale_segment():
    url = "https://acme.wd1.myworkdayjobs.com/Acme_Careers/job/Remote/Engineer_R1"
    assert opening_fetch.workday_json_url(url) == "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Acme_Careers/job/Remote/Engineer_R1"


def test_workday_json_url_returns_none_for_non_workday_urls():
    assert opening_fetch.workday_json_url("https://boards.greenhouse.io/stripe/jobs/1") is None
    assert opening_fetch.workday_json_url("https://pros.wd5.myworkdayjobs.com/PROS_Careers") is None  # no /job/ segment


def test_fetch_workday_extracts_and_strips_html(monkeypatch):
    payload = {
        "jobPostingInfo": {
            "title": "Software Engineer I",
            "location": "USA TX Houston Office",
            "startDate": "2026-09-18",
            "jobReqId": "R3608",
            "jobDescription": "<p>About us.</p><ul><li>Do X</li><li>Do Y</li></ul>",
        }
    }

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    monkeypatch.setattr(opening_fetch.requests, "get", lambda url, headers=None, timeout=None: _Resp())
    text = opening_fetch._fetch_workday("https://pros.wd5.myworkdayjobs.com/en-US/PROS_Careers/job/Software-Engineer-I_R3608")
    assert "Software Engineer I" in text and "Houston" in text and "R3608" in text
    assert "About us." in text and "Do X" in text and "Do Y" in text
    assert "<p>" not in text and "<li>" not in text


def test_fetch_text_prefers_workday_json_and_falls_back_to_browser(monkeypatch):
    monkeypatch.setattr(opening_fetch, "_fetch_workday", lambda url: "workday text")
    monkeypatch.setattr(opening_fetch, "_fetch_browser", lambda url: (_ for _ in ()).throw(AssertionError("should not be called")))
    assert opening_fetch._fetch_text("https://x.wd5.myworkdayjobs.com/x/job/y") == "workday text"

    monkeypatch.setattr(opening_fetch, "_fetch_workday", lambda url: None)
    monkeypatch.setattr(opening_fetch, "_fetch_browser", lambda url: "browser text")
    assert opening_fetch._fetch_text("https://boards.greenhouse.io/stripe/1") == "browser text"


def test_known_selector_matches_workday_and_greenhouse_by_host():
    assert opening_fetch._known_selector("https://pros.wd5.myworkdayjobs.com/x/job/y") is not None
    assert opening_fetch._known_selector("https://boards.greenhouse.io/stripe/jobs/1") is not None
    assert opening_fetch._known_selector("https://some-random-startup.com/careers/1") is None
