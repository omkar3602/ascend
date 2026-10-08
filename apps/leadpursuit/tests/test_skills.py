from services import skills


def test_is_grouped_detects_category_dicts():
    assert skills.is_grouped([{"category": "Languages", "items": ["Python"]}])
    assert not skills.is_grouped(["Python", "Flask"])
    assert not skills.is_grouped([])
    assert not skills.is_grouped(None)


def test_flatten_returns_flat_list_unchanged():
    assert skills.flatten(["Python", "Flask"]) == ["Python", "Flask"]
    assert skills.flatten(None) == []
    assert skills.flatten([]) == []


def test_flatten_concatenates_grouped_items_in_order():
    grouped = [
        {"category": "Languages", "items": ["Python", "Java"]},
        {"category": "Frameworks", "items": ["Flask", "React"]},
    ]
    assert skills.flatten(grouped) == ["Python", "Java", "Flask", "React"]


def test_flatten_ignores_non_string_junk_in_items():
    grouped = [{"category": "X", "items": ["Python", None, 5, "Flask"]}]
    assert skills.flatten(grouped) == ["Python", "Flask"]
