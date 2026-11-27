from apps.leadpursuit.db import db
from apps.leadpursuit.models import Company
from apps.leadpursuit.services import startup_search

YC = [
    {"slug": "lumen", "name": "Lumen Robotics", "one_liner": "Robots for warehouses", "website": "https://www.lumen.dev",
     "all_locations": "San Francisco, CA, USA", "team_size": 12, "batch": "Winter 2026", "industry": "Industrials",
     "tags": ["Robotics"], "regions": ["United States of America", "America / Canada"], "url": "https://www.ycombinator.com/companies/lumen"},
    {"slug": "oldco", "name": "OldCo", "one_liner": "Fintech for banks", "website": "https://oldco.com",
     "all_locations": "London", "team_size": 400, "batch": "Summer 2014", "industry": "Fintech",
     "tags": ["Fintech"], "regions": ["United Kingdom", "Remote"], "url": ""},
]


def test_search_filters_by_region_size_year_and_text():
    assert [r["slug"] for r in startup_search.search(where="us", companies=YC)[0]] == ["lumen"]
    assert [r["slug"] for r in startup_search.search(where="remote", companies=YC)[0]] == ["oldco"]
    assert [r["slug"] for r in startup_search.search(where="any", companies=YC)[0]] == ["lumen", "oldco"]  # newest first
    assert startup_search.search(where="any", max_team=50, companies=YC)[1] == 1
    assert startup_search.search(where="any", since_year=2020, companies=YC)[1] == 1
    assert [r["slug"] for r in startup_search.search(q="FINTECH", where="any", companies=YC)[0]] == ["oldco"]


def test_normalize_derives_domain_and_jobs_url():
    row = startup_search.find("lumen", companies=YC)
    assert row["domain"] == "lumen.dev" and row["year"] == 2026
    assert row["jobs_url"] == "https://www.ycombinator.com/companies/lumen/jobs"


def test_page_lists_and_add_creates_a_company(client, app, monkeypatch):
    monkeypatch.setattr(startup_search, "_load", lambda: YC)
    body = client.get("/leadpursuit/startups").get_data(as_text=True)
    assert "Lumen Robotics" in body and "OldCo" not in body and "Add to leads" in body

    client.post("/leadpursuit/startups/add", data={"slug": "lumen"})
    client.post("/leadpursuit/startups/add", data={"slug": "lumen"})  # twice -> still one row
    co = Company.query.one()
    assert (co.name, co.domain, co.careers_url) == ("Lumen Robotics", "lumen.dev", "https://www.ycombinator.com/companies/lumen/jobs")
    assert "On your board" in client.get("/leadpursuit/startups").get_data(as_text=True)
    assert "Lumen Robotics" in client.get("/leadpursuit").get_data(as_text=True)


def test_page_shows_an_error_when_the_list_cant_load(client, app, monkeypatch):
    def boom():
        raise OSError("offline")
    monkeypatch.setattr(startup_search, "_load", boom)
    assert "Couldn&#39;t load the YC list" in client.get("/leadpursuit/startups").get_data(as_text=True)
