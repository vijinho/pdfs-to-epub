"""Hermetic tests for the layout-aware structure pass (roadmap 35).

Model-free by design (the item's constraint): the Docling refinement layer
is driven through the injected ``layout_fn`` seam, the integration tests use
fake OCR results (no surya run), and the CLI/GUI wiring mirrors the item-37
patterns. Pins: boilerplate stripping, heading levels, list rendering,
table/TOC pass-through, image parity, role refinement (bbox coordinate
conversion), the annotation cache (fingerprint invalidation), the
run_surya_single integration (structured output + quality.json "layout" +
the flag-off base path unchanged), and the flag wiring.
"""

import json
import sys
from pathlib import Path

import pytest
from helpers import fake_hw, fake_ocr_writing_results, make_pdf, no_conda, no_epubs

import pdfs_to_epub.layout as layout
import pdfs_to_epub.pipeline as pipeline
import pdfs_to_epub.surya_worker as surya_worker


@pytest.fixture(autouse=True)
def block_docling(monkeypatch):
    """Keep the refinement layer deterministic: block the docling imports.

    The dev venv may carry Docling; every test pins the surya-structure core
    or injects its own layout_fn, so the default Docling path never runs.
    """
    for name in ("docling", "docling.datamodel", "docling.datamodel.pipeline_options",
                 "docling.document_converter", "docling.pipeline",
                 "docling.pipeline.standard_pdf_pipeline"):
        monkeypatch.setitem(sys.modules, name, None)


def _page(*blocks):
    """Build one results page dict from (label, order, html, bbox) tuples."""
    return {"page": 1, "image_bbox": None,
            "blocks": [{"label": lbl, "reading_order": i, "confidence": 0.9,
                        "html": html, "bbox": bbox}
                       for i, (lbl, html, bbox) in enumerate(blocks)]}


# ── render_page: boilerplate ─────────────────────────────────────────────

def test_boilerplate_stripped():
    """PageHeader/PageFooter blocks and page-number lines are stripped."""
    page = _page(
        ("PageHeader", "STREAM User Manual", [10, 700, 400, 730]),
        ("Text", "The inverter converts DC to AC power.", [10, 400, 400, 430]),
        ("PageFooter", "Copyright 2025 EcoFlow", [10, 30, 400, 60]),
        ("Text", "7", [200, 20, 220, 40]),
    )
    text, stats = layout.render_page(page)
    assert "STREAM User Manual" not in text
    assert "Copyright 2025 EcoFlow" not in text
    assert "\n7" not in text
    assert "The inverter converts DC to AC power." in text
    assert stats["stripped_boilerplate"] == 3


# ── render_page: headings ────────────────────────────────────────────────

def test_heading_levels_preserved():
    """SectionHeader blocks keep their <hN> level; untagged land at H2."""
    page = _page(
        ("SectionHeader", "<h1>Chapter One</h1>", [10, 600, 300, 630]),
        ("SectionHeader", "<h3>Subsection</h3>", [10, 500, 200, 520]),
        ("SectionHeader", "Plain header", [10, 400, 200, 420]),
        ("Text", "Body text.", [10, 300, 300, 320]),
    )
    text, stats = layout.render_page(page)
    assert "# Chapter One" in text
    assert "### Subsection" in text
    assert "## Plain header" in text
    assert stats["headings"] == 3


# ── render_page: lists / tables / captions / images ─────────────────────

def test_listgroup_rendered_as_list():
    """ListGroup <ol><li> markup becomes Markdown list items."""
    page = _page(
        ("ListGroup", "<ol><li>Read these instructions.</li><li>Keep them.</li></ol>",
         [10, 300, 400, 380]),
    )
    text, stats = layout.render_page(page)
    assert "Read these instructions." in text
    assert "Keep them." in text
    assert stats["lists"] == 1


def test_table_and_toc_pass_through():
    """Table and TableOfContents HTML pass through (pandoc renders them)."""
    html = "<table><tr><td>Item</td></tr></table>"
    page = _page(("Table", html, [10, 200, 400, 300]),
                 ("TableOfContents", html, [10, 400, 400, 600]))
    text, stats = layout.render_page(page)
    assert text.count(html) == 2
    assert stats["tables"] == 1  # the TOC is not counted as a table


def test_caption_kept_as_text():
    """Caption blocks keep their text and are counted."""
    page = _page(("Caption", "Figure 1: the inverter", [10, 100, 300, 120]))
    text, stats = layout.render_page(page)
    assert "Figure 1: the inverter" in text
    assert stats["captions"] == 1


def test_image_blocks_follow_base_rules():
    """Image blocks embed via the images map; errored blocks never render."""
    page = _page(("Picture", "", [10, 200, 300, 400]),
                 ("Picture", "", [10, 100, 300, 200]))
    page["blocks"][1]["error"] = True
    text, _ = layout.render_page(page, images={(1, 0): "images/p1.png"})
    assert "![page 1 image](images/p1.png)" in text


# ── refine_roles: coordinate conversion + containment ────────────────────

def test_footnote_role_by_centre_containment():
    """A block whose centre lands in a Docling footnote region takes the role.

    The surya bbox is image px (top-left origin) at the OCR dpi; the region
    is in points (bottom-left origin). H=792, dpi=96 (scale 0.75): the block
    [100,200,300,240] maps to l=75, b=792-240*0.75=612, r=225, t=792-200*0.75=642
    — centre (150, 627).
    """
    page = _page(("Text", "footnote text", [100, 200, 300, 240]))
    items = [{"page": 1, "label": "FOOTNOTE", "bbox": [60, 600, 240, 660]}]
    roles = layout.refine_roles(page, items, 792.0, 96)
    assert roles == {0: "footnote"}


def test_non_refine_labels_not_promoted():
    """Section headers/tables are surya's domain — the refinement ignores them."""
    page = _page(("Text", "body", [100, 200, 300, 240]))
    items = [{"page": 1, "label": "SECTION_HEADER", "bbox": [60, 400, 240, 460]},
             {"page": 1, "label": "TABLE", "bbox": [60, 400, 240, 460]}]
    assert layout.refine_roles(page, items, 792.0, 96) is None


def test_refine_roles_unusable_inputs():
    """Missing items/height/dpi degrade to None (the caller renders without roles)."""
    page = _page(("Text", "x", [100, 200, 300, 240]))
    items = [{"page": 1, "label": "FOOTNOTE", "bbox": [60, 400, 240, 460]}]
    assert layout.refine_roles(page, None, 792.0, 96) is None
    assert layout.refine_roles(page, items, None, 96) is None
    assert layout.refine_roles(page, items, 792.0, 0) is None


# ── render_page: refinement roles ────────────────────────────────────────

def test_footnote_role_renders_reference_and_definition():
    """Footnote blocks become an inline reference plus a page-end definition.

    The names are page-prefixed (B38): pages are joined into one document
    before pandoc, and bare per-page numbering would collide.
    """
    page = _page(("Text", "The footnote text.", [100, 200, 300, 240]))
    text, stats = layout.render_page(page, roles={0: "footnote"})
    assert "[^p1fn1]" in text
    assert "[^p1fn1]: The footnote text." in text
    assert stats["footnotes"] == 1


def test_code_role_renders_fenced_block():
    """Code blocks become fenced code blocks."""
    page = _page(("Text", "def f(): return 1", [100, 200, 300, 240]))
    text, stats = layout.render_page(page, roles={0: "code"})
    assert "```\ndef f(): return 1\n```" in text
    assert stats["code"] == 1


# ── annotate_pages: injection seam + cache ───────────────────────────────

def test_annotate_pages_uses_layout_fn_and_caches(tmp_path):
    """The injected layout_fn drives the layer; the second call hits the cache."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": "x" * 250}]))
    calls: list = []

    def fake_fn(path, pages):
        """Test helper: fake_fn — record the pages, return one footnote region."""
        calls.append(list(pages))
        return [{"page": 1, "label": "FOOTNOTE", "bbox": [10, 20, 300, 60]}]

    out = {1: [{"page": 1, "label": "FOOTNOTE", "bbox": [10, 20, 300, 60]}]}
    got = layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn)
    assert got == out
    assert calls == [[1]]
    # Cache hit: the fake is not called again.
    got2 = layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn)
    assert got2 == out
    assert calls == [[1]]
    assert (tmp_path / ".layout.json").exists()


def test_annotate_pages_cache_invalidates_on_content_change(tmp_path):
    """A fingerprint mismatch (size/sha256) recomputes — mtime alone does not."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": "x" * 250}]))
    calls: list = []

    def fake_fn(path, pages):
        """Test helper: fake_fn — record each computation."""
        calls.append(list(pages))
        return [{"page": 1, "label": "TEXT", "bbox": [10, 20, 300, 60]}]

    layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn)
    assert len(calls) == 1
    layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn)  # cached
    assert len(calls) == 1
    # Different content (different size) — recompute.
    pdf.write_bytes(make_pdf([{"text": "y" * 500}]))
    layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn)
    assert len(calls) == 2


def test_annotate_pages_none_when_layer_fails(tmp_path):
    """A layout_fn returning None yields None and writes no cache."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": "x" * 250}]))

    def fake_fn(path, pages):
        """Test helper: fake_fn — simulate Docling absence/failure."""
        return None

    assert layout.annotate_pages(pdf, [1], cache_dir=tmp_path, layout_fn=fake_fn) is None
    assert not (tmp_path / ".layout.json").exists()


def test_default_docling_fn_absent(monkeypatch, tmp_path):
    """The default layout_fn returns None when Docling is not installed."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": "x" * 250}]))
    assert layout._docling_annotations(pdf, [1]) is None


# ── run_surya_single integration ─────────────────────────────────────────

_GOOD = "The quick brown fox jumps over the lazy dog. " * 8

_RESULTS = {
    "book": [{
        "page": 1,
        "blocks": [
            {"label": "PageHeader", "reading_order": 0, "confidence": 0.9,
             "html": "STREAM User Manual", "bbox": [100, 50, 800, 90]},
            {"label": "SectionHeader", "reading_order": 1, "confidence": 0.9,
             "html": "<h2>Get Started</h2>", "bbox": [100, 120, 500, 160]},
            {"label": "ListGroup", "reading_order": 2, "confidence": 0.9,
             "html": "<ol><li>Install the microinverter.</li></ol>",
             "bbox": [100, 200, 700, 260]},
            {"label": "Text", "reading_order": 3, "confidence": 0.9,
             "html": _GOOD, "bbox": [100, 300, 800, 400]},
            {"label": "Text", "reading_order": 4, "confidence": 0.9,
             "html": "9", "bbox": [400, 700, 430, 720]},
        ],
    }]
}


def test_layout_pass_structures_ocr_pages(tmp_path, monkeypatch):
    """layout=True renders from surya's structure; quality.json records it."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", _RESULTS))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True, layout=True)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "## Get Started" in content          # heading level kept
    assert "Install the microinverter." in content  # list rendered
    assert "STREAM User Manual" not in content  # page header stripped
    assert "\n9" not in content                 # page number stripped
    assert _GOOD.rstrip() in content            # body text verbatim (trailing space stripped)

    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    ls = quality["layout"]
    assert ls["annotations"] is False   # Docling absent in the hermetic env
    assert ls["pages"] == 1
    assert ls["stripped_boilerplate"] == 2
    assert ls["headings"] == 1
    assert ls["lists"] == 1


def test_layout_off_keeps_base_rendering(tmp_path, monkeypatch):
    """Without the flag the base path is unchanged (headers promoted to H1)."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", _RESULTS))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True)
    content = md.read_text(encoding="utf-8")
    assert "# STREAM User Manual" in content    # base behaviour: header -> H1
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert "layout" not in quality


def test_layout_refinement_applied_via_annotation(tmp_path, monkeypatch):
    """Injected annotations promote a footnote block through the full path."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", _RESULTS))

    # The footnote region covers the "9" block's mapped position: H from the
    # real page, dpi 96 -> the block [400,700,430,720] maps into points
    # (scale applied to the pixel coordinates first, then y flipped).
    heights = layout.page_heights_pt(pdf)
    H = heights[1]
    scale = 72.0 / 96
    x0, y0, x1, y1 = 400, 700, 430, 720
    left, bottom, right, top = x0 * scale, H - y1 * scale, x1 * scale, H - y0 * scale
    region = {"page": 1, "label": "FOOTNOTE",
              "bbox": [left - 5, bottom - 5, right + 5, top + 5]}
    monkeypatch.setattr(surya_worker, "annotate_pages",
                        lambda p, pages, cache_dir=None: {1: [region]})

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True, layout=True)
    content = md.read_text(encoding="utf-8")
    assert "[^p1fn1]: 9" in content   # the page-number block became a footnote
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["layout"]["annotations"] is True
    assert quality["layout"]["footnotes"] == 1


# ── flag wiring (CLI + GUI bridge) ───────────────────────────────────────

def test_cli_layout_flag_reaches_process_pdf(monkeypatch, tmp_path):
    """cli.main --layout passes layout=True to process_pdf; off by default."""
    from pdfs_to_epub.cli import main

    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(make_pdf([{"text": _GOOD}]))
    settings = tmp_path / "settings.yml"
    settings.write_text("parallel: 1\ndpi: 96\nkeep_markdown: true\n")

    recorded: list[bool] = []

    def spy(pdf, source, output, *a, **k):
        """Test helper: spy — record the layout kwarg and return a converted shape."""
        recorded.append(k.get("layout", False))
        md = tmp_path / "out" / Path(pdf).stem / f"{Path(pdf).stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{Path(pdf).stem}.pdf",
                "stem": Path(pdf).stem, "md_file": str(md),
                "epub_file": str(tmp_path / "a.epub"), "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", spy)
    rc = main(["--layout", "--settings", str(settings), str(src), str(tmp_path / "out")])
    assert rc == 0
    assert recorded == [True]

    recorded.clear()
    rc = main(["--settings", str(settings), str(src), str(tmp_path / "out2")])
    assert rc == 0
    assert recorded == [False]  # off by default (fresh output dir — the first run marked the PDF done)


def test_gui_bridge_treats_layout_as_cli_only():
    """The GUI bridge parses --layout and reports it CLI-only (warn-and-ignore)."""
    from pdfs_to_epub import gui_bridge

    assert "layout" in gui_bridge.CLI_ONLY_FLAGS
    args = gui_bridge._build_parser().parse_args(["--layout"])
    assert args.layout is True

# ── Bug-fix pins (B36–B39, filed 2026-12-28 from the post-landing review) ──

def test_image_blocks_never_take_roles():
    """B36: a Picture inside a footnote region keeps its base image rendering.

    Promoting an image block would skip the renderer's img_idx increment while
    the images map still holds its key — every later image on the page would
    embed the wrong crop. refine_roles skips image labels.
    """
    # Block [100,200,300,240] at H=792, dpi=96 maps to centre (150, 627) pts —
    # inside the region [60,600,240,660] (so it WOULD take the role without
    # the image-label skip).
    page = _page(("Picture", "", [100, 200, 300, 240]),
                 ("Picture", "", [100, 500, 300, 540]))
    items = [{"page": 1, "label": "FOOTNOTE", "bbox": [60, 600, 240, 660]}]
    assert layout.refine_roles(page, items, 792.0, 96) is None


def test_role_does_not_resurrect_skipped_blocks():
    """B37: skipped/errored blocks never appear — base parity, role or not."""
    page = _page(("Text", "skipped footnote", [100, 200, 300, 240]))
    page["blocks"][0]["skipped"] = True
    text, stats = layout.render_page(page, roles={0: "footnote"})
    assert text == ""
    assert stats["footnotes"] == 0


def test_footnote_names_unique_across_pages():
    """B38: footnote reference names differ between pages (page-prefixed), so
    pandoc never resolves one page's reference to the other page's definition."""
    page1 = _page(("Text", "footnote one", [100, 200, 300, 240]))
    page2 = {"page": 2, "image_bbox": None,
             "blocks": [{"label": "Text", "reading_order": 0, "confidence": 0.9,
                         "html": "footnote two", "bbox": [100, 200, 300, 240]}]}
    t1, _ = layout.render_page(page1, roles={0: "footnote"})
    t2, _ = layout.render_page(page2, roles={0: "footnote"})
    ref1 = t1.split("\n\n")[0]
    ref2 = t2.split("\n\n")[0]
    assert ref1 != ref2
    assert "[^p1fn1]" in t1 and "[^p2fn1]" in t2


def test_cache_hit_returns_requested_pages_only(tmp_path):
    """B39: a cache written for pages [1,2] queried with [2] returns only {2}
    (the cache is document-level; the contract is the requested page set)."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": "x" * 250}]))

    def fake_fn(path, pages):
        """Test helper: fake_fn — one item per requested page."""
        return [{"page": p, "label": "TEXT", "bbox": [10, 20, 300, 60]} for p in pages]

    layout.annotate_pages(pdf, [1, 2], cache_dir=tmp_path, layout_fn=fake_fn)
    got = layout.annotate_pages(pdf, [2], cache_dir=tmp_path, layout_fn=fake_fn)
    assert set(got.keys()) == {2}


def test_skipped_image_blocks_still_embed():
    """B40 (B37 regression): surya marks image blocks "skipped" by design
    (skipped as OCR targets, not dropped — the base path embeds them). The
    layout pass must embed them with their images-map indices intact.

    Discriminating: a skipped image followed by a normal image — the regression
    drops the skipped block AND shifts the normal block's index (it would embed
    the first image on the second block), so both embeds are asserted.
    """
    page = _page(("Picture", "", [10, 200, 300, 400]),
                 ("Picture", "", [10, 100, 300, 200]))
    page["blocks"][0]["skipped"] = True
    text, _ = layout.render_page(
        page, images={(1, 0): "images/first.png", (1, 1): "images/second.png"})
    assert "![page 1 image](images/first.png)" in text
    assert "![page 1 image](images/second.png)" in text
