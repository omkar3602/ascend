from services import opening_fetch
from services.llm_schema import OpeningDetails


def test_unreadable_page_returns_found_false_without_calling_the_model(monkeypatch):
    monkeypatch.setattr(opening_fetch, "_fetch_text", lambda url: None)
    called = []
    monkeypatch.setattr(opening_fetch.llm, "complete_json", lambda *a, **kw: called.append(1))
    result = opening_fetch.fetch_opening("https://dead.example/job/1")
    assert result.found is False
    assert not called  # no point spending a call on a page we couldn't read


def test_readable_page_is_handed_to_the_model(monkeypatch):
    monkeypatch.setattr(opening_fetch, "_fetch_text", lambda url: "Backend Engineer at Acme. Remote. Requires Python.")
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
