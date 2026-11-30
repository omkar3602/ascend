"""Keep and Dismiss on Discover save without reloading the page (#133): core/static/discover.js takes the
day tabs and the rows from the page each decision answers with. These hold the markup it relies on."""
import re

import pytest

from app import create_app
from core.db import db
from tests.dbutil import fresh_url

ROWS = "\n".join(f"Databricks,Data Engineer {n},\"New York, NY\",https://jobs.example/{n}" for n in range(3))
APPS = [("/leadpursuit/discover", "Company,Opening title,Location,Opening link\n" + ROWS, "/leadpursuit/discover/import"),
        ("/dreamlist/discover", "Company,Role,Location,Link\n" + ROWS, "/dreamlist/discover/import")]


@pytest.fixture
def client(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
        from apps.dreamlist import imports
        imports.add_target("Databricks", "https://databricks.example", "")
        db.session.commit()
    return app.test_client()


@pytest.mark.parametrize("path,rows,importer", APPS)
def test_a_decision_answers_with_the_parts_the_page_swaps_in(client, path, rows, importer):
    client.post(importer, data={"csv_text": rows, "day": "2026-11-30"})
    page = client.get(path).get_data(as_text=True)
    assert "/core/static/discover.js" in page
    ids = re.findall(r'id="dv-row-(\d+)"', page)
    assert len(ids) == 3
    action = re.search(r'<form class="dv-decide" method="post" action="([^"]+)"', page).group(1)
    day = re.search(r'name="day" value="([^"]+)"', page).group(1)
    answer = client.post(action, data={"day": day, "action": f"dismiss:{ids[1]}"}, follow_redirects=True).get_data(as_text=True)
    assert re.findall(r'id="dv-row-(\d+)"', answer) == ids                       # same rows, same order, so the page can stay put
    assert answer.count('class="dv-decide"') == 1 and answer.count('class="dv-days"') == 1
    assert "2 to review" in answer and "Dismissed</span>" in answer
