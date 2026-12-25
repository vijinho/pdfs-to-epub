"""C1: --lang flag / settings key flows into front-matter lang."""

from pdfs_to_epub.metadata import front_matter_for, inject_metadata
from pdfs_to_epub.settings import validate_settings


def test_lang_in_front_matter(tmp_path):
    md = tmp_path / "doc.md"
    inject_metadata(md, {"title": "T"}, lang="fr")
    text = md.read_text()
    assert "lang: fr" in text


def test_front_matter_lang_default_en(tmp_path):
    front = front_matter_for(tmp_path / "doc.pdf", {"title": "T"})
    assert front["lang"] == "en"


def test_lang_in_validation():
    s = validate_settings({"lang": "de"})
    assert s["lang"] == "de"
    s2 = validate_settings({"lang": ""})
    assert s2["lang"] == "en"
