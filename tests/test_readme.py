"""#114: the READMEs' pictures exist, and every picture in docs/images/ is used."""
import os
import re

import pytest

from app import ROOT

READMES = ("README.md", "apps/autoapply/README.md", "apps/leadpursuit/README.md", "apps/tailorkit/README.md")


def pictures(readme):
    with open(os.path.join(ROOT, readme)) as fh:
        found = re.findall(r'<img src="([^"]+)"[^>]*\balt="[^"]+"', fh.read())
    return {os.path.normpath(os.path.join(os.path.dirname(readme), src)) for src in found}


@pytest.mark.parametrize("readme", READMES)
def test_every_picture_and_link_exists(readme):
    with open(os.path.join(ROOT, readme)) as fh:
        text = fh.read()
    links = set(re.findall(r'\]\((?!https?:|#)([^)#]+)', text)) | set(re.findall(r'<img [^>]*src="(?!https?:)([^"]+)"', text))
    missing = [link for link in links if not os.path.exists(os.path.join(ROOT, os.path.dirname(readme), link))]
    assert missing == []


def test_no_picture_is_left_over():
    used = set().union(*(pictures(r) for r in READMES))
    assert {os.path.join("docs", "images", name) for name in os.listdir(os.path.join(ROOT, "docs", "images")) if not name.startswith(".")} == used


@pytest.mark.parametrize("readme", READMES + ("docs/design/mockups/README.md",))
def test_the_readmes_name_no_one(readme):
    with open(os.path.join(ROOT, readme)) as fh:
        assert not re.search(r"omkar|jahagirdar", fh.read(), re.I)
