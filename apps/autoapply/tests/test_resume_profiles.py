"""#177: which resume each job goes out with."""
import pytest

from apps.autoapply.automation import resume_profiles as rp
from core import settings


@pytest.mark.parametrize("title, family, expected", [
    ("Data Engineer", None, rp.DATA),
    ("Senior Analytics Engineer", None, rp.DATA),
    ("Software Engineer, Data Platform", None, rp.DATA),     # data words win over software ones
    ("ETL Developer", None, rp.DATA),
    ("Data Analyst", None, rp.DATA),                         # the Data Engineer resume covers analyst roles
    ("Machine Learning Engineer", None, rp.ML),
    ("Machine Learning Data Engineer", None, rp.ML),         # ML words win over data ones
    ("ML Engineer II", None, rp.ML),
    ("AI Engineer", None, rp.ML),
    ("Software Engineer, LLM Applications", None, rp.ML),
    ("Data Scientist", None, rp.ML),
    ("Applied Scientist", None, rp.ML),
    ("Backend Engineer", None, rp.BACKEND),
    ("Full-Stack Developer", None, rp.BACKEND),
    ("Software Engineer I", None, rp.BACKEND),
    ("SDE 2", None, rp.BACKEND),
    ("Engineer", "DATA_SCIENCE", rp.DATA),                   # the title says nothing: Tsenta's family decides
    ("Engineer", "SOFTWARE_ENGINEERING", rp.BACKEND),
    ("Solutions Consultant", "CONSULTING", None),            # nothing fits: the default resume
    ("Maintenance Technician", None, None),                  # "ai" only as a whole word
    ("", None, None),
])
def test_titles_route_to_the_right_resume(title, family, expected):
    assert rp.variant(title, family) == expected


def test_a_variant_uses_its_profile_id_and_an_empty_one_means_the_default():
    assert rp.profile_id(rp.DATA) is None and rp.profile_id(None) is None
    settings.set_text("autoapply.profile_data", "  cm-data-1  ")
    try:
        assert rp.profile_id(rp.DATA) == "cm-data-1" and rp.profile_id(rp.ML) is None
    finally:
        settings.set_text("autoapply.profile_data", "")
    assert rp.label(rp.ML) == "ML/AI" and rp.label(None) == "Default"


def test_the_profile_ids_are_on_the_settings_page(client=None):
    from app import create_app
    page = create_app({"TESTING": True}, background=False).test_client().get("/settings").get_data(as_text=True)
    assert "Data Engineer resume" in page and "Software Engineer resume" in page and "ML/AI resume" in page
