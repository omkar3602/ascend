from services import latex
from tests.conftest import needs_latex, sample_resume


def test_escape_neutralises_tex_specials():
    assert latex.escape(r"50% of $5 & #1_a {x} ~ ^ \input{/etc/passwd}") == (
        r"50\% of \$5 \& \#1\_a \{x\} \textasciitilde{} \textasciicircum{} \textbackslash{}input\{/etc/passwd\}"
    )


def test_bold_markup_becomes_textbf_and_an_unpaired_marker_is_dropped():
    assert latex.tex("Built **Kafka** pipelines at **2M+** scale") == r"Built \textbf{Kafka} pipelines at \textbf{2M+} scale"
    assert latex.tex("odd **marker here") == "odd marker here"
    assert latex.plain("**Title**") == "Title"


def test_unicode_is_mapped_or_dropped():
    assert latex.escape("a → b ≥ 3 – ok") == r"a $\rightarrow$ b $\geq$ 3 – ok"
    assert latex.escape("emoji 🚀") == "emoji "


def test_only_http_and_mailto_links_survive():
    assert latex.url("https://x.com/a%20b#c") == r"https://x.com/a\%20b\#c"
    assert latex.url("mailto:jane@example.com") == "mailto:jane@example.com"
    assert latex.url("javascript:alert(1)") is None and latex.url("") is None


@needs_latex
def test_renders_a_one_page_pdf(tmp_path):
    pdf = latex.compile_pdf(latex.render_tex(sample_resume()), str(tmp_path))
    pages, overflow = latex.page_info(pdf)
    assert pages == 1 and overflow == ""
    assert (tmp_path / "resume.tex").exists() and not (tmp_path / "resume.log").exists()


@needs_latex
def test_tighter_levels_fit_more(tmp_path):
    long = sample_resume(bullets_per_job=6, projects=3)
    counts = [latex.page_info(latex.compile_pdf(latex.render_tex(long, lvl), str(tmp_path / str(lvl))))[0] for lvl in range(3)]
    assert counts[0] > 1 and counts == sorted(counts, reverse=True)


def test_control_characters_become_spaces():
    assert latex.escape("Primary\x14Languages") == "Primary Languages"
