from apps.tailorkit.services import pdf_text


def _w(text, x0, x1, bold=False):
    return {"text": text, "x0": x0, "x1": x1, "fontname": "ABC+CMBX10" if bold else "ABC+CMR10"}


def test_bold_runs_are_marked_and_merged():
    words = [_w("Built", 0, 20), _w("AWS", 23, 40, True), _w("Lambda", 43, 70, True), _w("jobs", 73, 90)]
    assert pdf_text._line_text(words) == "Built **AWS Lambda** jobs"


def test_no_space_where_only_the_font_changes_and_wide_gaps_become_columns():
    words = [_w("30%", 0, 20, True), _w(".", 20.2, 22), _w("Intern", 30, 60, True), _w("2024", 300, 330)]
    assert pdf_text._line_text(words) == "**30%**. **Intern** || 2024"
