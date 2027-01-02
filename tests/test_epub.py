"""Real tests for pdfs_to_epub.epub (sanitize_markdown transforms + pandoc cmd construction)."""

import zipfile
from pathlib import Path

import pdfs_to_epub.json_utils as json_utils
from pdfs_to_epub.epub import (
    _balance_block_tags,
    _ensure_mathml_props,
    _is_legacy_emphasis,
    _repair_crossed_inline_tags,
    compute_markdown_repairs,
    sanitize_markdown,
)


def _write_mathml_zip(epub: Path, opf: bytes, docs: dict) -> None:
    """Test helper: _write_mathml_zip — a minimal EPUB-shaped zip (B82 fixture).

    `docs` maps entry name -> bytes; the OPF and documents mirror the pandoc
    shape the mathml pass sees (manifest items with hrefs into the zip).
    """
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("EPUB/content.opf", opf)
        for name, data in docs.items():
            zf.writestr(name, data)


def test_ensure_mathml_props_declares_missing(tmp_path):
    """The nav item gains mathml when its document has <math> (B82);
    already-declared items and math-free documents are untouched."""
    epub = tmp_path / "book.epub"
    opf = (b'<package><manifest>'
           b'<item id="nav" href="nav.xhtml" properties="nav" />'
           b'<item id="c1" href="text/ch001.xhtml" properties="mathml" />'
           b'<item id="c2" href="text/ch002.xhtml" />'
           b'</manifest></package>')
    _write_mathml_zip(epub, opf, {
        "EPUB/nav.xhtml": b"<html><math>x</math></html>",
        "EPUB/text/ch001.xhtml": b"<html><math>y</math></html>",
        "EPUB/text/ch002.xhtml": b"<html>plain</html>",
    })
    assert _ensure_mathml_props(epub) == 1
    with zipfile.ZipFile(epub) as zf:
        out = zf.read("EPUB/content.opf")
        # The nav item extends its existing property list; the declared item
        # and the math-free item keep their exact bytes.
        assert b'properties="nav mathml"' in out
        assert b'<item id="c1" href="text/ch001.xhtml" properties="mathml" />' in out
        assert b'<item id="c2" href="text/ch002.xhtml" />' in out
        assert zf.read("EPUB/nav.xhtml") == b"<html><math>x</math></html>"


def test_ensure_mathml_props_fsyncs_the_rewrite(tmp_path, monkeypatch):
    """Roadmap 121: the EPUB rewrite fsyncs the tmp data before the rename
    and the directory entry after it; B94's best-effort wrap is unchanged —
    a fsync failure would still degrade to 0, never fail the build."""
    epub = tmp_path / "book.epub"
    opf = (b'<package><manifest>'
           b'<item id="nav" href="nav.xhtml" />'
           b'</manifest></package>')
    _write_mathml_zip(epub, opf, {
        "EPUB/nav.xhtml": b"<html><math>x</math></html>",
    })
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    assert _ensure_mathml_props(epub) == 1
    assert len(calls) == 2  # fsync_file(tmp) + fsync_dir(epub)


def test_ensure_mathml_props_no_math_leaves_zip_alone(tmp_path):
    """No MathML anywhere → 0 and the file bytes are untouched (B82 fast path)."""
    epub = tmp_path / "book.epub"
    _write_mathml_zip(epub,
                      b'<package><manifest>'
                      b'<item id="nav" href="nav.xhtml" />'
                      b'</manifest></package>',
                      {"EPUB/nav.xhtml": b"<html>no math</html>"})
    before = epub.read_bytes()
    assert _ensure_mathml_props(epub) == 0
    assert epub.read_bytes() == before


def test_ensure_mathml_props_oserror_returns_zero(tmp_path):
    """B90: the mathml pass never fails a build — an OSError (missing or
    unreadable file) degrades silently like the BadZipFile path; before
    the fix the OSError propagated (the background-job path turned it into
    a traceback + exit 1 even though the EPUB built fine)."""
    assert _ensure_mathml_props(tmp_path / "missing.epub") == 0


def test_ensure_mathml_props_write_failure_returns_zero(tmp_path, monkeypatch):
    """B94: the pass never fails a build — a write-path IO failure (the tmp
    write raising, e.g. a read-only directory or ENOSPC) degrades silently
    like the read path; the partial tmp is removed so no half-written copy
    is left beside the original. Before the fix the OSError propagated
    through the unwrapped call site — the pipeline recorded a complete EPUB
    as failed, and the rebuild path recorded the book as failed."""
    epub = tmp_path / "book.epub"
    opf = (b'<package><manifest>'
           b'<item id="nav" href="nav.xhtml" />'
           b'</manifest></package>')
    _write_mathml_zip(epub, opf, {
        "EPUB/nav.xhtml": b"<html><math>x</math></html>",
    })
    before = epub.read_bytes()

    def partial_then_raise(target, entries):
        Path(target).write_bytes(b"partial-zip")   # a half-written tmp
        raise PermissionError(13, "read-only file system")

    monkeypatch.setattr("pdfs_to_epub.epub.write_zip_entries",
                        partial_then_raise)
    assert _ensure_mathml_props(epub) == 0
    assert epub.read_bytes() == before               # the original stands
    assert not (tmp_path / "book.tmp.epub").exists()  # the partial tmp is gone


def test_sanitize_strips_empty_src_image(tmp_path):
    """Tests sanitize strips empty src image."""
    md = tmp_path / "a.md"
    md.write_text("# Title\n\n![Technical illustration]()DIRECT and press ON/STANDBY\n")
    findings = sanitize_markdown(md)
    assert findings["empty_images"] == 1
    text = md.read_text()
    assert "![" not in text
    assert "*Technical illustration*" in text


def test_sanitize_empty_src_image_no_alt_fully_drops(tmp_path):
    """Tests sanitize empty src image no alt fully drops."""
    md = tmp_path / "a.md"
    md.write_text("# T\n\n![]()\n")
    sanitize_markdown(md)
    assert "![" not in md.read_text()


def test_sanitize_moves_page_spans_out_of_headings(tmp_path):
    """Tests sanitize moves page spans out of headings."""
    md = tmp_path / "a.md"
    md.write_text(
        "# T\n\n## <span id=\"page-1-0\"></span><span id=\"page-1-2\"></span>**Heading**\n\n"
        "Body <span id=\"page-8-0\"></span>![img](_page_8_Diagram_1.jpeg)\n"
    )
    findings = sanitize_markdown(md)
    assert findings["page_spans"] == 2  # both heading spans moved out
    text = md.read_text()
    head_line = next(line for line in text.splitlines() if line.startswith("## "))
    assert "<span" not in head_line
    assert "<span id=\"page-1-0\"></span>" in text
    assert "<span id=\"page-1-2\"></span>" in text
    # body spans are preserved
    assert "<span id=\"page-8-0\"></span>" in text


def test_sanitize_strips_fffe_and_ffff(tmp_path):
    """Tests sanitize strips U+FFFE/U+FFFF (XML 1.0 forbids them — B32)."""
    md = tmp_path / "a.md"
    md.write_text("# Title\n\nsolar panels into grid\ufffecompliant AC\uffffmore\n")
    findings = sanitize_markdown(md)
    assert findings["fffe_ffff"] == 2
    text = md.read_text()
    assert "\ufffe" not in text and "\uffff" not in text
    assert "solar panels into gridcompliant ACmore" in text


def test_sanitize_keeps_content(tmp_path):
    """Tests sanitize keeps content."""
    md = tmp_path / "a.md"
    original = "# Title\n\n![real](real.jpeg)\n\n## Heading\n\nBody\n"
    md.write_text(original)
    findings = sanitize_markdown(md)
    assert not any(findings.values())  # clean file — every category zero
    assert md.read_text() == original


def test_sanitize_missing_file_no_findings(tmp_path):
    """Tests sanitize missing file returns no findings (all categories zero)."""
    findings = sanitize_markdown(tmp_path / "nope.md")
    assert not any(findings.values())


def test_sanitize_cleans_markup_in_front_matter_title(tmp_path):
    """Tests sanitize cleans markup in front matter title."""
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: <span id=\"page-0-0\"></span>[About This Manual](#page-0-0)\ndate: '2026-01-01'\n---\n\nBody\n")
    findings = sanitize_markdown(md)
    assert findings["front_matter"] == 1
    text = md.read_text()
    assert "title: About This Manual" in text
    assert "span" not in text


def test_sanitize_drops_empty_subject_keeps_other_keys(tmp_path):
    """Empty subject/author front-matter keys drop; title + unknown keys survive."""
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: T\nsubject: ''\nauthor: ''\npublisher: Acme\n---\n\nBody\n")
    sanitize_markdown(md)
    text = md.read_text()
    assert "subject:" not in text
    assert "author:" not in text
    assert "title: T" in text
    assert "publisher: Acme" in text  # unknown keys preserved


def test_table_math_passthrough_verbatim():
    """A1: table/math blocks survive _markdown_from_results verbatim and are not stripped by sanitize_markdown."""
    from pdfs_to_epub.surya_worker import _markdown_from_results

    results = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "table", "reading_order": 1, "html": "<table><tr><td>A</td></tr></table>"},
                    {"label": "equation", "reading_order": 2, "html": "<math><mi>x</mi></math>"},
                    {"label": "text", "reading_order": 0, "html": "<p>Hello <b>world</b></p>"},
                ],
            }
        ]
    }
    md = _markdown_from_results(results, "doc")
    assert "<table><tr><td>A</td></tr></table>" in md
    assert "<math><mi>x</mi></math>" in md
    assert "<p>" not in md  # text block cleaned

    # sanitize_markdown must not destroy the table/math blocks
    md_file = None
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        md_file = Path(td) / "a.md"
        md_file.write_text(md)
        sanitize_markdown(md_file)
        assert "<table><tr><td>A</td></tr></table>" in md_file.read_text()
        # B46: the math block survives, now carrying the MathML namespace —
        # an unnamed <math> is invalid in XHTML (RSC-005).
        assert '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>' in md_file.read_text()


def test_inline_formatting_kept_and_other_tags_stripped():
    """A2: only b/i/sup/sub/em/strong survive; all other inline tags are stripped."""
    from pdfs_to_epub.surya_worker import _markdown_from_results

    results = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "text", "reading_order": 0,
                     "html": '<p><b>bold</b> <i>italic</i> <sup>2</sup> <sub>3</sub> <em>em</em> <strong>strong</strong> <u>underline</u> <span class="x">span</span> <a href="#y">link</a></p>'},
                ],
            }
        ]
    }
    md = _markdown_from_results(results, "doc")
    assert "<b>bold</b>" in md
    assert "<i>italic</i>" in md
    assert "<sup>2</sup>" in md
    assert "<sub>3</sub>" in md
    assert "<em>em</em>" in md
    assert "<strong>strong</strong>" in md
    assert "<u>" not in md
    assert "<span" not in md
    assert "<a " not in md
    # text content survives
    assert "bold" in md and "underline" in md and "span" in md and "link" in md


def test_sanitize_drops_img_without_src(tmp_path):
    """Src-less raw <img> tags are dropped, alt kept as italics (RSC-005)."""
    md = tmp_path / "img.md"
    md.write_text('Table <img alt="Battery icon"/>\n<img alt="Eye icon"/>\n<img src="real.png" alt="kept"/>\n')
    findings = sanitize_markdown(md)
    # Both src-less tags are repaired; the src-carrying one is a no-op
    # (kept verbatim) and must NOT count as a finding.
    assert findings["img_tags"] == 2
    t = md.read_text()
    assert '<img alt="Battery icon"/>' not in t
    assert '*Battery icon*' in t
    assert 'src="real.png"' in t


def test_sanitize_drops_img_without_src_and_alt(tmp_path):
    """Src-less <img> with no alt is dropped entirely."""
    md = tmp_path / "img2.md"
    md.write_text('Icon <img/>\nrest\n')
    findings = sanitize_markdown(md)
    assert findings["img_tags"] == 1
    assert '<img' not in md.read_text()


def _fake_pandoc_run(captured):
    """Build a subprocess.run fake that records commands and fakes pandoc output.

    pandoc's `--output` names the EPUB path; the fake writes a stub there so
    the post-build existence check (epub.py:301) passes. epubcheck calls carry
    no `--output` — they are recorded and answered with empty output.
    """
    class FakeResult:
        """Minimal stand-in for subprocess.CompletedProcess (rc 0, no output)."""
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        """Record the command; create the named output file when present."""
        captured.append(list(cmd))
        if "--output" in cmd:
            Path(cmd[cmd.index("--output") + 1]).write_bytes(b"fake-epub")
        return FakeResult()

    return fake_run


def test_pandoc_build_uses_cover_image_metadata(tmp_path, monkeypatch):
    """B15: the cover is passed to pandoc as `cover-image`, not `cover`.

    pandoc 3.11's EPUB writer reads the `cover-image` metadata key; the old
    `cover` key was silently ignored, so every EPUB shipped cover-less.
    The subprocess is faked out — this pins the command construction only.
    """
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("---\ntitle: Cover Test\n---\n\n# Chapter 1\n\nBody.\n")
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")  # marker bytes; only existence matters here

    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))
    ok, messages = epub_mod.make_epub(md, tmp_path / "book.epub", cover=cover)
    assert ok, messages
    pairs = [(c[i], c[i + 1]) for c in captured for i in range(len(c) - 1)]
    meta_vals = [v for k, v in pairs if k == "--metadata"]
    assert f"cover-image:{cover}" in meta_vals
    assert not any(v.startswith("cover:") for v in meta_vals)


def test_pandoc_build_missing_cover_skips_metadata(tmp_path, monkeypatch):
    """A cover path that does not exist adds no --metadata arg (pandoc would fail on it)."""
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("---\ntitle: No Cover\n---\n\n# Chapter 1\n\nBody.\n")

    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))
    ok, messages = epub_mod.make_epub(md, tmp_path / "book.epub", cover=tmp_path / "missing.png")
    assert ok, messages
    pairs = [(c[i], c[i + 1]) for c in captured for i in range(len(c) - 1)]
    assert not any(k == "--metadata" for k, _ in pairs)


def test_make_epub_force_bypasses_freshness_skip(tmp_path, monkeypatch):
    """Roadmap 74: ``force=True`` re-derives the EPUB even when it looks
    fresh (newer than the Markdown); the default keeps the skip heuristic.

    The freshness guard exists to skip expensive rebuilds in the pipeline;
    an explicit ``--fix-epub --rebuild`` must never skip.
    """
    import os
    import time

    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("# T\n\nBody.\n")
    epub = tmp_path / "book.epub"
    epub.write_bytes(b"old-epub")
    # Make the EPUB NEWER than the Markdown — the skip condition's state.
    now = time.time()
    os.utime(md, (now - 10, now - 10))
    os.utime(epub, (now, now))

    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))

    # Default: the fresh-looking EPUB is skipped — pandoc never runs.
    ok, messages = epub_mod.make_epub(md, epub)
    assert ok, messages
    assert any("[EPUB SKIP]" in m for m in messages)
    assert captured == []

    # force=True: the rebuild always runs.
    ok, messages = epub_mod.make_epub(md, epub, force=True)
    assert ok, messages
    assert captured, "force=True must bypass the freshness skip"


def test_make_epub_epubcheck_skip(tmp_path, monkeypatch):
    """Roadmap 77: ``epubcheck=False`` skips the best-effort build-time
    probe entirely; the default runs it (the conversion path is unchanged).
    The repair mode's ``--no-epubcheck`` passes the flag through
    ``rebuild_epub_file`` → ``make_epub``."""
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("# T\n\nBody.\n")
    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))
    probe_calls = {"n": 0}

    def probe(epub_file, *args, **kwargs):
        probe_calls["n"] += 1
        return True, [], []

    monkeypatch.setattr(epub_mod, "run_epubcheck", probe)

    ok, messages = epub_mod.make_epub(md, tmp_path / "a.epub")
    assert ok, messages
    assert probe_calls["n"] == 1          # the default runs the build-time probe

    ok, messages = epub_mod.make_epub(md, tmp_path / "b.epub", epubcheck=False)
    assert ok, messages
    assert probe_calls["n"] == 1          # the skip adds nothing


def test_make_epub_epubcheck_skip_strict_passes(tmp_path, monkeypatch):
    """Roadmap 77: with ``epubcheck=False`` the ``strict_epub`` gate has no
    evidence to enforce — the build passes (the skip is the user's explicit
    choice, never a silent failure)."""
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("# T\n\nBody.\n")
    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))

    def probe(epub_file, *args, **kwargs):
        # If the probe ever ran, its ERROR lines would fail the strict gate.
        return True, [], ["ERROR(RSC-005): fake"]

    monkeypatch.setattr(epub_mod, "run_epubcheck", probe)
    ok, messages = epub_mod.make_epub(md, tmp_path / "c.epub",
                                      strict_epub=True, epubcheck=False)
    assert ok, messages


def test_sanitize_math_classification(tmp_path):
    """B46: <math> content is classified — LaTeX-only → $...$; pure MathML →
    namespaced; mixed → unwrapped with LaTeX runs wrapped."""
    md = tmp_path / "a.md"
    md.write_text(
        "Text <math>\\overline{o}</math> end\n"
        "<math display=\"block\">\\begin{array}{c} 1 \\\\ 1 \\end{array}</math>\n"
        "<math><mi>x</mi></math>\n"
        "<td><math>\\hat{a} tw.<sup>6</sup><td></td></math></td>\n"
    )
    findings = sanitize_markdown(md)
    assert findings["math"] == 4  # every <math> tag is repaired
    text = md.read_text()
    # LaTeX-only content becomes inline math.
    assert "$\\overline{o}$" in text
    assert "<math>\\overline{o}</math>" not in text
    assert "$\\begin{array}{c} 1 \\\\ 1 \\end{array}$" in text
    # Pure MathML keeps its wrapper, gaining the namespace (RSC-005 fix).
    assert '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>' in text
    # Mixed content: wrapper unwrapped, LaTeX run wrapped, stray tags kept,
    # and the empty <td></td> inside the math dropped (a bare td inside a td
    # is invalid XML — B46/ch038).
    assert "<math>\\hat{a}" not in text
    assert "$\\hat{a} tw.$" in text
    assert "<sup>6</sup>" in text
    assert "<td></td>" not in text


def test_sanitize_escapes_all_asterisks(tmp_path):
    """B46: every literal asterisk escapes — no markdown emphasis remains,
    so nothing can cross raw tags (RSC-016 FATAL → RSC-012 nav cascade)."""
    md = tmp_path / "a.md"
    md.write_text(
        "The asterisk * indicates hypothetical.\n"
        "**Bold** stays bold.\n"
        "5 * 7 and 8 * 9 lone.\n"
        "sea <b>**-</b>seal (vb.) <b>***</b>seal (n.)\n"
    )
    findings = sanitize_markdown(md)
    # 1 + 4 + 2 + (2 + 3) = 12 asterisks, each escaped once.
    assert findings["emphasis_escapes"] == 12
    text = md.read_text()
    assert "asterisk \\* indicates" in text
    assert "\\*\\*Bold\\*\\*" in text  # all asterisks escape, words kept
    assert "5 \\* 7 and 8 \\* 9" in text
    # Index-marker asterisks inside <b> tags stay literal — a protected
    # pair inside <b> parsed as <strong> and still crossed (ch213).
    assert "<b>\\*\\*-</b>seal" in text
    assert "<b>\\*\\*\\*</b>seal" in text


def test_sanitize_escapes_underscore_runs(tmp_path):
    """B46: '___' fill-in placeholders escape; single '_' (LaTeX subscripts)
    is untouched; front-matter values are not escaped (YAML is raw)."""
    md = tmp_path / "a.md"
    md.write_text(
        "---\ntitle: a * b_c\n---\n\n"
        "clauses with <sup>___</sup> <i>ntt</i>\n"
        "subscript \\hat{0}_{1,1,1} stays\n"
    )
    findings = sanitize_markdown(md)
    # The '___' run is one repair site (escaped as \_\_\_); the
    # front-matter '*' and the single '_' subscript run are untouched.
    assert findings["emphasis_escapes"] == 1
    text = md.read_text()
    assert "<sup>\\_\\_\\_</sup>" in text
    assert "\\hat{0}_{1,1,1}" in text  # single underscore untouched
    assert "title: a * b_c" in text  # front matter raw — no escapes


def test_plain_markdown_keeps_emphasis_raw():
    """Roadmap 135 (--plain-markdown): the emphasis-escape pass is skipped
    entirely — hand-written markdown below the legacy-emphasis gate keeps its
    **bold**, lone asterisks, and underscore runs raw. The default path
    (plain_markdown=False, the OCR corpus shape) is unchanged: every run
    escapes. Every other pass is unaffected by the flag."""
    body = ("Some **bold** phrase and a lone * stray.\n"
            "Fill-in ___ placeholder stays.\n")
    text, findings = compute_markdown_repairs(body, plain_markdown=True)
    assert findings["emphasis_escapes"] == 0
    assert "**bold**" in text          # the pair stays raw
    assert "* stray" in text           # the lone asterisk stays raw
    assert "___ placeholder" in text   # the underscore run stays raw
    # The gate still fails on this body (one balanced pair < the minimum),
    # so the default path escapes every run — the flag is the only opt-out.
    text2, findings2 = compute_markdown_repairs(body)
    assert findings2["emphasis_escapes"] > 0
    assert "\\*\\*bold\\*\\*" in text2
    assert "\\_\\_\\_ placeholder" in text2


def test_sanitize_repairs_malformed_img(tmp_path):
    """B46: malformed src-less <img> tags are repaired — the alt text is
    kept in italics, the tag dropped, and the line tail preserved."""
    md = tmp_path / "a.md"
    md.write_text(
        'Table <img alt="Arabic script: x |\nrest of tag"/>\nafter\n'
        'Row <img 195="" alt="Icon of a person|&lt;/p&gt;/> tail text\n'
    )
    sanitize_markdown(md)
    text = md.read_text()
    assert "<img" not in text  # both malformed tags dropped
    assert "*Arabic script: x*" in text  # unclosed-quote alt recovered
    assert "*Icon of a person*" in text  # numeric-attr tag: alt kept, tail preserved
    assert "tail text" in text


def test_sanitize_img_wellformed_keeps_tail(tmp_path):
    """B46: a well-formed src-less img becomes alt italics; text after the
    tag survives (the grab spans to end of line)."""
    md = tmp_path / "a.md"
    md.write_text('Table <img alt="Battery icon"/>trailing text\n')
    sanitize_markdown(md)
    text = md.read_text()
    assert "*Battery icon*" in text
    assert "trailing text" in text


def test_sanitize_normalizes_every_img_on_a_line(tmp_path):
    """B46 regression: tables carry many <img> tags per line — every one
    is processed, not just the first (an end-of-line grab left later tags
    raw, failing epubcheck with 'img missing required attributes')."""
    md = tmp_path / "a.md"
    md.write_text('<tr><td><img alt="Vulture symbol"/></td><td><img alt="Reed symbol"/></td></tr>\n')
    sanitize_markdown(md)
    text = md.read_text()
    assert "<img" not in text
    assert "*Vulture symbol*" in text
    assert "*Reed symbol*" in text


def test_sanitize_balances_unclosed_raw_tags(tmp_path):
    """B46: raw block tags unclosed at end of line get their closes
    appended (OCR table garbage), so the next line's content is not nested
    inside them — <p> inside <p> fails epubcheck (RSC-005)."""
    md = tmp_path / "a.md"
    md.write_text('<table><tr><td><p>cell\n<p>fresh\n')
    sanitize_markdown(md)
    text = md.read_text()
    assert "</p></td></tr></table>" in text
    assert "<p>fresh</p>" in text


def test_sanitize_strips_orphan_closes_of_split_table(tmp_path):
    """B46: a split table's opens get closed on the opening line; the
    continuation line's orphaned closes are stripped — end tags without
    matching start tags fail XML (RSC-016)."""
    md = tmp_path / "a.md"
    md.write_text('<table><tr><td><p>cell\ncontent</p></p></td></tr></table>\n')
    sanitize_markdown(md)
    lines = md.read_text().split("\n")
    assert lines[0] == "<table><tr><td><p>cell</p></td></tr></table>"
    assert lines[1] == "content"


def test_sanitize_balancer_skips_code_fences(tmp_path):
    """B46: the balancer must not touch code-fence content."""
    md = tmp_path / "a.md"
    md.write_text('```\n<p>unclosed\n```\n<p>real\n')
    sanitize_markdown(md)
    text = md.read_text()
    assert "<p>unclosed\n```" in text  # no close injected inside the fence
    assert "<p>real</p>" in text


def test_balance_gate_well_formed_multiline_untouched():
    """B87: the document-wide balance gate — a well-formed multi-line
    document (every tracked non-void tag's opens == closes) comes back
    byte-identical. The per-line pass would churn it: an open on its own
    line gets its close appended and the real closes on later lines are
    stripped as orphans of the empty per-line stack."""
    text = ("<table>\n<thead>\n<tr><th>a</th></tr>\n</thead>\n"
            "<tbody>\n<tr><td>1</td></tr>\n</tbody>\n</table>\n")
    out, n = _balance_block_tags(text)
    assert out == text
    assert n == 0


def test_balance_gate_excludes_code_fences():
    """B87: fence lines never enter the gate's counts — tags inside a
    code fence do not touch the stack, so a fence carrying an unclosed
    open must not disable the gate for the balanced document outside.
    If fence tags counted, the gate would fall through to the per-line
    pass and the well-formed table below would churn."""
    text = ("```\n<td>1\n```\n"
            "<table>\n<tr><td>1</td></tr>\n</table>\n")
    out, n = _balance_block_tags(text)
    assert out == text
    assert n == 0


def test_balance_quoted_gt_in_attribute_untouched():
    """B98: a `>` inside a quoted attribute value no longer ends the tag
    match — a well-formed self-closing tag with a quoted `>` is not
    misread as an unclosed open, so the B87 gate skips the document and
    it comes back byte-identical (no spurious close appended)."""
    text = "<p>keep</p>\n<span title=\"a>b\"/>\n"
    out, n = _balance_block_tags(text)
    assert out == text
    assert n == 0


def test_balance_quoted_gt_single_quotes():
    """B98: the quote-aware scan covers single-quoted attribute values
    too — the same well-formed self-closing tag survives untouched."""
    text = "<p>keep</p>\n<span title='a>b'/>\n"
    out, n = _balance_block_tags(text)
    assert out == text
    assert n == 0


def test_balance_unbalanced_quote_falls_back():
    """B98: unbalanced-quote garbage falls back to the first-`>` misparse
    (conservative — the pre-B98 behaviour is unchanged): the unclosed open
    still counts, the gate fires, and the per-line pass appends its
    close."""
    text = "<span title=\"a>\n"
    out, n = _balance_block_tags(text)
    assert out == "<span title=\"a></span>\n"
    assert n == 1


def test_sanitize_legacy_emphasis_kept_raw(tmp_path):
    """Magazine lesson: calibre/marker-era markdown emphasis survives — a body
    with >= LEGACY_EMPHASIS_MIN_PAIRS balanced pairs and no <b>** index
    entries keeps its asterisks raw so pandoc parses emphasis natively."""
    md = tmp_path / "a.md"
    md.write_text(
        "**FREDERIC J. HASKIN**\n"
        "*Illustrated from photographs taken by*\n"
        "**ERNEST HALLEN**\n"
    )
    sanitize_markdown(md)
    text = md.read_text()
    assert "\\*" not in text  # nothing escaped
    assert "**FREDERIC J. HASKIN**" in text
    assert "*Illustrated from photographs taken by*" in text


def test_sanitize_emphasis_below_threshold_escaped(tmp_path):
    """Magazine lesson: two balanced pairs are not enough — the B46 escape path
    stays (stray-asterisk OCR text can pair by accident; three is the bar)."""
    md = tmp_path / "a.md"
    md.write_text("**Bold one**\n*Italic one*\n")
    findings = sanitize_markdown(md)
    assert findings["emphasis_escapes"] == 6  # 4 + 2 asterisks, all escaped
    text = md.read_text()
    assert "\\*\\*Bold one\\*\\*" in text
    assert "\\*Italic one\\*" in text


def test_sanitize_bold_in_b_guard_wins_over_pairs(tmp_path):
    """Magazine lesson (ch213 guard): one `<b>**...**</b>` index entry keeps the
    whole file on the escape path — losing emphasis beats crossing tags."""
    md = tmp_path / "a.md"
    md.write_text(
        "sea <b>**-</b>seal (vb.)\n"
        "**Real emphasis**\n"
        "*Also real*\n"
        "**And more**\n"
    )
    sanitize_markdown(md)
    text = md.read_text()
    assert "<b>\\*\\*-</b>seal" in text
    # The genuine pairs are escaped too — the guard is file-wide, conservative.
    assert "\\*\\*Real emphasis\\*\\*" in text


def test_sanitize_br_normalised(tmp_path):
    """Magazine lesson (fix 5): bare <br> becomes <br /> (XHTML void element,
    epubcheck RSC-005/016); already-slashed forms are untouched."""
    md = tmp_path / "a.md"
    md.write_text("one<br>two<br >three<BR>four<br/>five<br />six\n")
    sanitize_markdown(md)
    text = md.read_text()
    assert "one<br />two" in text
    assert "two<br />three" in text
    assert "three<br />four" in text
    assert "four<br/>five" in text   # already slashed — unchanged
    assert "five<br />six" in text   # already slashed — unchanged


def test_repair_crossed_inline_tags_reorders():
    """Magazine lesson (fix 6): a crossing's closings are reordered — the buried
    opener's inner tag closes first; content is never touched. Each reorder
    and each dropped orphan counts as an adjustment (roadmap 71 findings)."""
    out, n = _repair_crossed_inline_tags("<strong>a<em>b</strong></em>")
    assert out == "<strong>a<em>b</em></strong>"
    assert n == 2  # the reordered </em> + the dropped orphan </em>
    out, n = _repair_crossed_inline_tags("<b>a<i>b</b>c</i>")
    assert out == "<b>a<i>b</i></b>c"
    assert n == 2


def test_repair_crossed_inline_tags_orphan_and_unclosed():
    """Magazine lesson (fix 6): an orphan closer is dropped; unclosed openers
    close in reverse order at the end — each counts as an adjustment."""
    out, n = _repair_crossed_inline_tags("a</em>b")
    assert out == "ab"
    assert n == 1  # the orphan closer dropped
    out, n = _repair_crossed_inline_tags("<em><strong>x")
    assert out == "<em><strong>x</strong></em>"
    assert n == 2  # both unclosed openers closed


def test_repair_crossed_inline_tags_skips_fences():
    """Magazine lesson (fix 6): fenced code content passes through untouched —
    its tags are literal content, not markup to repair."""
    text = "```\n<em>x\n```\n<p>y</em>"
    out, n = _repair_crossed_inline_tags(text)
    assert "<em>x\n```" in out          # fence content verbatim
    assert "<p>y" in out                # orphan closer outside the fence dropped
    assert "</em>" not in out.split("```")[-1]
    assert n == 1  # only the dropped orphan counts


def test_is_legacy_emphasis_shapes():
    """Magazine lesson: detection fires only on genuine multi-pair emphasis and
    is vetoed by the ch213 in-<b> guard."""
    assert _is_legacy_emphasis("**Alpha**\n*Beta*\n**Gamma**") is True      # 3 pairs
    assert _is_legacy_emphasis("**Alpha**\n*Beta*") is False                # 2 pairs
    assert _is_legacy_emphasis("<b>**x**</b> **Alpha** *Beta* **Gamma**") is False  # guard
    assert _is_legacy_emphasis("asterisk * indicates.\n5 * 7 8 * 9") is False  # strays
