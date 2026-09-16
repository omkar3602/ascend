import pytest

from services.llm_schema import DraftEmail, OpeningDetails, ResumeImport, TailoredResumeContent, to_structured_output_schema


def _walk_objects(node, path="$"):
    if isinstance(node, dict):
        if node.get("type") == "object" or "properties" in node:
            assert node.get("additionalProperties") is False, f"{path} lacks additionalProperties:false"
        for k, v in node.items():
            _walk_objects(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _walk_objects(v, f"{path}[{i}]")


@pytest.mark.parametrize("model", [DraftEmail, TailoredResumeContent, ResumeImport, OpeningDetails])
def test_every_response_schema_forbids_extra_fields(model):
    schema = to_structured_output_schema(model)
    assert schema["type"] == "object"
    _walk_objects(schema)


def test_tailoring_schema_has_no_field_for_facts():
    props = to_structured_output_schema(TailoredResumeContent)["properties"]
    assert set(props) == {"summary", "experience_rewrites", "project_rewrites", "emphasized_skills"}
