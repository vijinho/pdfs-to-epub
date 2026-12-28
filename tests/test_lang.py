"""C1: --lang flag / settings key flows into front-matter lang.

Item 19 (2026-12-28): also pins that `lang` never leaks into the surya_ocr
argv — surya_ocr has no language flag (Surya 2.5 auto-detects 90+ languages),
so the tag is EPUB-metadata-only.
"""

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


def test_lang_never_reaches_the_surya_command_line(tmp_path, monkeypatch):
    """Item 19: `lang` must not leak into the surya_ocr argv.

    The backend accepts `lang` per the OCRBackend contract but forwards
    nothing: surya_ocr has no language flag (verified 2026-12-28 via
    `--help`) and Surya 2.5 auto-detects the document language. The tag
    reaches the EPUB front matter only (pinned above). force_ocr=True
    bypasses the text-layer fast path so the command build is exercised.
    """
    from helpers import fake_ocr_writing_results, touch_pdf

    import pdfs_to_epub.surya_worker as surya_worker

    # Placeholder bytes suffice: force_ocr skips the text-layer probe, so
    # nothing parses the PDF; extract_block_images tolerates the invalid file.
    pdf = touch_pdf(tmp_path / "doc.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "doc",
                                                 {"doc": [{"page": 1, "blocks": [
                                                     {"label": "text", "reading_order": 0,
                                                      "confidence": 0.9, "html": "hello"}]}]},
                                                 seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, lang="fr", force_ocr=True)
    assert md is not None  # The fake OCR ran to completion.
    assert len(seen) == 1
    cmd = seen[0]
    # No language flag of any shape — not --lang/--language/-l, nor the bare tag.
    assert not any(a in ("--lang", "--language", "-l") for a in cmd)
    assert "fr" not in cmd
