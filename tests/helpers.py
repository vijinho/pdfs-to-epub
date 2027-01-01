"""Shared test-side helpers.

Purpose: common scaffolding reused by the end-to-end test files.

Inputs: a pytest tmp_path (and fakes/monkeypatches where noted); each helper
takes small explicit arguments rather than sharing state.

Outputs: placeholder PDFs, src/out layouts, settings files, hardware dicts,
fake OCR backends, the loaded GUI module, and the repair-mode fixtures
(markdown/EPUB builders + the epubcheck/make_epub seam patches) —
everything the end-to-end tests need to drive the real pipeline without
real subprocesses or Qt display.

Pipeline position: these helpers sit at the top of the test stack. They
occupy the same inputs the CLI/GUI would consume (a src/ dir of PDFs, a
settings.yml, a hardware_json dict, an OCR backend), then let the tests
exercise the real OCR -> Markdown -> EPUB chain with the external side
effects (conda activation, EPUB/pandoc spawning) neutralized.

Import as `from helpers import ...` (pytest prepends the tests/ dir to sys.path).
"""

import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pdfs_to_epub.repair as rp  # the repair fixtures below patch this module's seams

# Absolute path to the GUI script, resolved from this file's location so the
# helper works regardless of the pytest invocation directory.
_GUI_PATH = Path(__file__).resolve().parent.parent / "pdfs-to-epub-gui.py"
# Lazily-created singleton holding the offscreen QApplication (see qapp()).
_APP = None


class FakeProc:
    """Subprocess stand-in reporting a scripted exit code (poll/wait/kill).

    Shared by the EPUB retry tests (owner + worker + CLI delegation): one
    place owns the fake-job shape so every front end scripts rc the same way.
    """

    def __init__(self, rc):
        """Script the exit code poll()/wait() report."""
        self._rc = rc

    def poll(self):
        """Report the scripted exit code (job already finished)."""
        return self._rc

    def kill(self):
        """No-op — the fake job is already done."""

    def wait(self, timeout=None):
        """Report the scripted exit code."""
        return self._rc


# WinAnsiEncoding octal escapes for the common typographic characters —
# the test fonts declare /Encoding /WinAnsiEncoding, so these bytes decode
# to the right code points (pdfium does not apply PDFDocEncoding by default).
_PDFDOC_MAP = {
    "\u2022": 0o225,  # • bullet   (WinAnsi 0x95)
    "\u2013": 0o226,  # – en dash  (WinAnsi 0x96)
    "\u2014": 0o227,  # — em dash  (WinAnsi 0x97)
    "\u2018": 0o221,  # ' left quote  (WinAnsi 0x91)
    "\u2019": 0o222,  # ' right quote (WinAnsi 0x92)
    "\u201c": 0o223,  # " left double quote (WinAnsi 0x93)
    "\u201d": 0o224,  # " right double quote (WinAnsi 0x94)
    "\u2026": 0o205,  # … ellipsis (WinAnsi 0x85)
    "\u00a0": 0o240,  # non-breaking space (0xA0)
}


def _escape_pdf_string(text: str) -> str:
    """Escape a PDF string literal: backslash, parens."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_string(text: str) -> str:
    """Encode text as a PDF string with WinAnsiEncoding semantics.

    Mapped typographic characters become their WinAnsi octal escapes (the
    test fonts declare /Encoding /WinAnsiEncoding); other Latin-1-range
    characters pass through as literal bytes; anything beyond falls back to
    BOM'd UTF-16BE hex (best effort).
    """
    if text.isascii():
        return f"({_escape_pdf_string(text)})"
    parts: list[str] = []
    for ch in text:
        if ch.isascii():
            parts.append(_escape_pdf_string(ch))
        elif ch in _PDFDOC_MAP:
            parts.append(f"\\{_PDFDOC_MAP[ch]:03o}")
        elif ord(ch) < 256:
            parts.append(f"\\{ord(ch):03o}")  # Latin-1 byte — pdfium maps it 1:1
        else:
            # Out of PDFDocEncoding range — BOM'd UTF-16BE hex for the whole
            # string (decode may vary by consumer; never crashes).
            return f"<FEFF{text.encode('utf-16-be').hex().upper()}>"
    return f"({''.join(parts)})"


def make_pdf(pages: list) -> bytes:
    """Build a minimal valid PDF; one page per entry in `pages`.

    Shared by the born-digital, cover, surya-parsing, and structure tests —
    hand-written bytes (no pypdfium2 needed to build), so every machine can
    generate real PDFs hermetically instead of depending on a local samples/
    tree.

    Each entry: {"text": str | None, "image": bool, "lines": list | None,
    "invisible": bool}.
    - "text": drawn as a single Helvetica Tj at 72,720 (12pt). "invisible"
      adds render mode 3 (Tr 3) so the text is an invisible OCR overlay.
    - "lines": list of {"text": str, "size": int, "bold": bool, "x": float,
      "y": float} — each line drawn as its own text object (Helvetica /
      Helvetica-Bold at the given size), stacked from y=720 downward at 1.5x
      the line size; explicit x/y place a cell precisely (table columns).
      The structure tests need font-size, bold, and column variation; this
      is their only source.
    - "image": a 2x2 gray XObject scaled to the full page (coverage ~1.0).
    Page size 612x792 pt (Letter).
    """
    n = len(pages)
    # Object map: 1 catalog, 2 pages, 3 Helvetica, 4 Helvetica-Bold; page i
    # (0-indexed) occupies 5+3i (page obj), 6+3i (content stream), 7+3i
    # (image xobject, when present).
    objs: dict = {}
    kids = " ".join(f"{5 + 3 * i} 0 R" for i in range(n))
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode()
    objs[3] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/Encoding /WinAnsiEncoding >>")
    objs[4] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
                b"/Encoding /WinAnsiEncoding >>")

    for i, spec in enumerate(pages):
        page_obj, content_obj = 5 + 3 * i, 6 + 3 * i
        img_obj = 7 + 3 * i
        resources = "/Font << /F1 3 0 R /F2 4 0 R >>"
        if spec.get("image"):
            resources += f" /XObject << /Im0 {img_obj} 0 R >>"
        objs[page_obj] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << {resources} >> /Contents {content_obj} 0 R >>"
        ).encode()
        # Content stream: text draw and/or full-page image placement.
        parts = []
        if spec.get("lines"):
            y = 720
            for line in spec["lines"]:
                font = "/F2" if line.get("bold") else "/F1"
                size = int(line.get("size", 12))
                # Explicit x/y place a cell precisely (table columns); otherwise
                # lines stack from the top at 1.5x the line size.
                ly = line.get("y", y)
                lx = line.get("x", 72)
                parts.append(f"BT {font} {size} Tf {lx} {ly} Td "
                             f"{_pdf_string(line['text'])} Tj ET")
                y = ly - max(round(size * 1.5), 6)
        elif spec.get("text"):
            # "invisible": True draws the text with render mode 3 (Tr 3) — the
            # invisible OCR-overlay signature the born-digital provenance check
            # detects (roadmap item 44). Default: visible (render mode 0 fill).
            tr = " 3 Tr" if spec.get("invisible") else ""
            parts.append(f"BT /F1 12 Tf{tr} 72 720 Td {_pdf_string(spec['text'])} Tj ET")
        if spec.get("image"):
            parts.append("q 612 0 0 792 0 0 cm /Im0 Do Q")
        stream = "\n".join(parts).encode() or b" "
        objs[content_obj] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
        if spec.get("image"):
            # 2x2 gray image: 4 raw bytes, no filter.
            objs[img_obj] = (
                b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 "
                b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 4 >>\n"
                b"stream\n\x00\x00\x00\x00\nendstream"
            )

    # xref table with real offsets.
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict = {}
    for num in sorted(objs):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + objs[num] + b"\nendobj\n"
    xref_pos = len(out)
    size = max(objs) + 1
    out += f"xref\n0 {size}\n".encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, size):
        if num in offsets:
            out += f"{num:010d} 00000 n \n".encode()
        else:
            # Gap (e.g. an unused image slot) — a free entry keeps the table valid.
            out += f"{num:010d} 00000 f \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    return bytes(out)


def touch_pdf(path, data=b"%PDF-1.4"):
    """Write a placeholder PDF at path (creating parents); return it."""
    path = Path(path)  # Accept both str and Path callers uniformly.
    path.parent.mkdir(parents=True, exist_ok=True)  # Ensure intermediate dirs exist; never fail on present dirs.
    path.write_bytes(data)  # Write the placeholder bytes — content is irrelevant, only the path matters.
    return path


def count_driven_size(monkeypatch, module, script):
    """Drive inbox size-stability by poll count (B68): patch module._size with
    a per-file sequence of scripted sizes.

    Entry N is the size reported at poll N; after the sequence is exhausted the
    last entry sticks, so a poll-count change cannot silently flip the verdict.
    Files absent from `script` read real sizes. Stability verdicts then come
    from the sequence — never from a sleep side effect.

    `module` is the pdfs_to_epub.inbox module object; `script` maps Path ->
    list[int | None] (None simulates a raced-away file at that poll).
    """
    real = module._size
    counts: dict[Path, int] = {}

    def scripted(p: Path) -> int | None:
        """Return the scripted size for this file's next poll (sticky tail)."""
        seq = script.get(p)
        if seq is None:
            return real(p)
        n = counts.get(p, 0)
        counts[p] = n + 1
        return seq[min(n, len(seq) - 1)]

    monkeypatch.setattr(module, "_size", scripted)


def layout(tmp_path, names=("a.pdf", "b.pdf")):
    """Create src/ + out/ under tmp_path with one placeholder PDF each; return (src, out, [pdfs])."""
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)  # exist_ok: tmp_path is fresh but the layout may be built twice in one test.
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    # Touch each named PDF via touch_pdf so placeholder bytes + parent creation stay consistent.
    return src, out, [touch_pdf(src / n) for n in names]


def write_md(out, stem, text="# done\n"):
    """Write <out>/<stem>/<stem>.md (the OCR write shape); return the path."""
    md = Path(out) / stem / f"{stem}.md"  # Match the OCR backend's output layout exactly.
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(text)
    return md


def write_opf(book_dir, title=None, creators=(), date=None, language=None):
    """Write a minimal Calibre metadata.opf (DC elements) beside the PDF; return its path.

    Shared by the metadata tests (front-matter merge) and the stage-chain tests
    (MetadataStage routing) — same curated-library shape real Calibre writes:
    dc:title, one dc:creator per author (opf:role="aut"), optional dc:date,
    optional dc:language (B83 — the curated language source).
    """
    lines = [
        "<?xml version='1.0' encoding='utf-8'?>",
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">',
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">',
    ]
    if title:
        lines.append(f"<dc:title>{title}</dc:title>")
    for c in creators:
        lines.append(f'<dc:creator opf:file-as="{c}" opf:role="aut">{c}</dc:creator>')
    if date:
        lines.append(f"<dc:date>{date}</dc:date>")
    if language:
        lines.append(f"<dc:language>{language}</dc:language>")
    lines += ["</metadata>", "</package>"]
    opf = Path(book_dir) / "metadata.opf"
    opf.write_text("\n".join(lines), encoding="utf-8")
    return opf


def settings_file(tmp_path, content="parallel: 1\ndpi: 96\nkeep_markdown: true\n"):
    """Write a settings.yml under tmp_path; return the path."""
    f = tmp_path / "settings.yml"
    f.write_text(content)  # Minimal valid settings: parallelism, dpi, keep-markdown toggle.
    return f


def fake_hw(**overrides):
    """The hardware_json() dict the end-to-end tests inject (all keys present)."""
    hw = {"cores": 4, "model": "test cpu", "ram_mb": 16384, "vram_mb": 8192,
          "gpu_name": "test gpu", "gpu_vendor": "NVIDIA",
          "parallel": 2}
    hw.update(overrides)  # Callers override individual keys (e.g. parallel, vram_mb).
    return hw


def fake_backend(record=None, out_lines="# OCR\n",
                 available: bool = True, run_error: BaseException | str | None = None):
    """Return an OCR backend fake that writes the Markdown, records the call
    (stem into `record`), and exposes the full call as a dict on `.calls`.

    The record is keyed by argument name — appending a new backend kwarg never
    shifts positional assertions (the tuple record did; index assertions had to
    move twice when consensus/layout followed force_ocr).

    Opt-in failure modes (B48): `available=False` makes is_available() report
    False (the unavailable-backend branch); `run_error` (an exception or a
    message) makes run() raise after recording the call — so tests can assert
    the call arguments and still exercise the failure branch. Defaults keep
    the success-only behaviour every existing test relies on.
    """
    class FakeBackend:
        name = "fake"  # Mirror the real backend's `name` attribute so dispatch checks pass.

        def __init__(self):
            self.calls = []  # Full call dicts, for assertions on any argument.

        def is_available(self):
            return available  # opt-in False exercises the unavailable branch (B48).

        def run(self, pdf_path, output_dir, *, parallel, dpi,
                cpu_cores=None, keep_alive=True, progress_cb=None, page_range=None,
                force_ocr=False, consensus=False, layout=False, deadline=None):
            # Record the call when the caller asked for one — the token
            # is appended to `record` (a list) before the dict is logged.
            if record is not None:
                record.append("ocr")
            # Log the full invocation by argument name so tests can assert on
            # each argument without positional indices.
            self.calls.append({"pdf_path": Path(pdf_path), "parallel": parallel,
                               "dpi": dpi, "cpu_cores": cpu_cores,
                               "keep_alive": keep_alive, "page_range": page_range,
                               "force_ocr": force_ocr, "consensus": consensus,
                               "layout": layout, "deadline": deadline})
            if run_error is not None:
                # Raise after recording so the call is assertable (B48).
                err = run_error if isinstance(run_error, BaseException) else RuntimeError(str(run_error))
                raise err
            # Write the Markdown in the pipeline's expected shape, keyed off the PDF stem.
            md = Path(output_dir) / Path(pdf_path).stem / f"{Path(pdf_path).stem}.md"
            md.parent.mkdir(parents=True, exist_ok=True)
            md.write_text(out_lines)
            return md  # Return the markdown path, matching the real backend's contract.

    return FakeBackend()  # Fresh instance per call so tests cannot leak .calls across each other.


def fake_ocr_writing_results(out_dir, stem, results, seen=None, seen_kw=None,
                             rc=0, out="ok\n"):
    """Build a _run_ocr_subprocess stand-in that writes `results` to results.json.

    Returns the fake; `seen` (a list, when given) receives each cmd and
    `seen_kw` (a list, when given) receives each call's kwargs (e.g. the
    B45 page-scaled timeout) so tests can assert on --page_range
    presence/values, on which flags the worker passes to surya_ocr (e.g.
    that `lang` never leaks into the argv), and on the timeout budget.

    Opt-in failure modes (B49): `rc` (exit code) and `out` (stdout text) are
    parameterised — a non-zero rc reaches the caller as a failing OCR run.
    results.json is still written, so a failing rc is visible even when
    results exist (the success-only default pinned ("ok\\n", 0) everywhere).
    """
    def fake(cmd, env, pdf_name, timeout=3600, health_probe=None):
        """Test helper: fake."""
        if seen is not None:
            seen.append(cmd)
        if seen_kw is not None:
            seen_kw.append({"timeout": timeout})
        mdc = Path(out_dir) / stem
        mdc.mkdir(parents=True, exist_ok=True)
        (mdc / "results.json").write_text(json.dumps(results), encoding="utf-8")
        return (out, rc)  # parameterised stdout + exit code (B49)
    return fake


def tsv(rows: list[tuple[float, str, int]]) -> str:
    """Build a tesseract TSV with one word row per tuple (roadmap 53).

    `rows` is (confidence, text, line_num) tuples; each becomes a level-5
    word row in a single block/paragraph, and line_num decides which line
    the word belongs to. Shared by the preprocessing and consensus tests.
    """
    header = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
              "left\ttop\twidth\theight\tconf\ttext")
    out = [header]
    for i, (conf, text, line_num) in enumerate(rows):
        out.append(f"5\t1\t1\t1\t{line_num}\t{i + 1}\t0\t0\t10\t10\t{conf}\t{text}")
    return "\n".join(out)


def no_conda(monkeypatch):
    """Neutralize the CLI's conda activation."""
    import pdfs_to_epub.cli as cli  # Import inside the function so test-time import stays lazy.
    monkeypatch.setattr(cli, "_activate_conda", lambda: None)  # Skip conda activation; tests must not touch the environment.


def no_epubs(monkeypatch, rc=0):
    """Neutralize background EPUB spawning in the CLI.

    `rc` is the exit code every fake job reports (B50): 0 keeps the success
    path; 1 exercises the CLI's failed-job branch — failure recording plus
    the bounded retry path (patch epub_jobs._backoff_wait to skip the
    backoff waits).
    """
    from unittest.mock import MagicMock

    import pdfs_to_epub.cli as cli

    def fake_job():
        """Test helper: fake_job."""
        job = MagicMock()  # Stand-in for the subprocess handle the CLI uses.
        job.poll.return_value = rc  # poll() reports the requested exit code.
        job.wait.return_value = rc
        job.returncode = rc
        return job

    # Replace the CLI's EPUB spawner: every caller gets a terminated fake job,
    # so the CLI's completion/wait path is exercised without launching pandoc.
    # ``force`` accepted — the roadmap 85 converted branch passes it.
    monkeypatch.setattr(cli, "_make_epub_bg",
                        lambda md, epub, strict_epub=False, cover=None, force=False: fake_job())


def no_gui_epubs(gui, monkeypatch, rc=0):
    """Neutralize pandoc spawning in the GUI worker.

    _make_epub launches a fake job (returns "launched") and _wait_for_epub_jobs is
    patched to report every tracked job as `rc` — the worker's done-marking path
    is then exercised end to end.

    `rc` (B50): 0 keeps the success path; 1 exercises the worker's failed-job
    branch (the retry path additionally needs launch_epub_job +
    _backoff_wait patched by the test — the real spawner would run pandoc).
    """
    launched = []  # Track epub paths passed to fake_make_epub so fake_wait can report them done.

    def fake_make_epub(self, pdf, md, epub):
        launched.append(epub)
        return "launched"  # Report success so the worker proceeds to its done-marking path.

    def fake_wait(self):
        return [(f, rc) for f in launched]  # Report every tracked job with the requested exit code.

    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", fake_make_epub)
    monkeypatch.setattr(gui.ConversionWorker, "_wait_for_epub_jobs", fake_wait)


def load_gui_module():
    """Load pdfs-to-epub-gui.py as a module (no Qt import at module level)."""
    # spec_from_file_location loads the GUI script without importing it as a
    # package module — it must not execute Qt-bound top-level code at import time.
    root = str(_GUI_PATH.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    spec = importlib.util.spec_from_file_location("pdfs_to_epub_gui", _GUI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # Execute the module body; Qt stays lazy inside methods.
    return module


def qapp():
    """Singleton offscreen QApplication for GUI-worker tests."""
    global _APP
    import os
    # Set the platform before any Qt widget import; setdefault avoids clobbering an explicit override.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if _APP is None:
        from PySide6.QtWidgets import QApplication
        # Reuse an existing instance if one was created elsewhere (e.g. by another test).
        _APP = QApplication.instance() or QApplication(sys.argv)
    return _APP


def qt_env_guard():
    """Snapshot QT_QPA_PLATFORM; return a callable that restores it (B81).

    qapp() writes os.environ.setdefault directly — no monkeypatch can undo a
    plain env write, so the first GUI test leaves the variable set for the
    whole process and every later test sees it. The autouse fixture in
    tests/conftest.py takes a guard before each test and calls the returned
    restore in teardown, so the pre-test state comes back either way. The
    QApplication singleton itself persists by design (see qapp()).
    """
    import os
    key = "QT_QPA_PLATFORM"
    had = key in os.environ
    prev = os.environ.get(key)

    def restore():
        """Restore the snapshotted platform setting (absent or exact value)."""
        if had:
            os.environ[key] = prev
        else:
            os.environ.pop(key, None)

    return restore


def _git(cwd, *args):
    """Run git in cwd; fail loudly on error (fixture setup helper).

    Shared by the script test suites (test_fleet_sync.py, test_release.py) —
    the fixture git repos need it to init, commit, tag, and push locally,
    without a network.
    """
    import subprocess
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args}: {r.stderr}"


def _git_config(cwd):
    """Per-repo identity so fixture commits work without global git config.

    Shared by the script test suites (test_fleet_sync.py, test_release.py).
    """
    _git(cwd, "config", "user.email", "test@example.com")
    _git(cwd, "config", "user.name", "Test")


# ── repair-mode fixtures (roadmap 116 split of test_repair.py) ──────────────

# A dirty markdown fixture: one heading page-anchor span (RSC-005) and one
# bare <br> (the magazine fix 5) — two distinct repair categories.
DIRTY = "# T\n\n## <span id=\"page-1-0\"></span>H\n\nx<br>y\n"
# A clean fixture: no tags, no emphasis chars, no front matter.
CLEAN = "# T\n\nClean body text.\n"


# A dirty XHTML chapter: bare <br> (the magazine fix 5), crossed em/strong (the magazine fix
# 6), and an unclosed <p> (B46) — four findings across three categories.
DIRTY_CHAPTER = (
    "<html xmlns=\"http://www.w3.org/1999/xhtml\"><head><title>t</title></head>"
    "<body><p>a<br>b</p>\n<em>x<strong>y</em></strong>\n<p>unclosed\n"
    "</body></html>")
# A clean chapter: one closed paragraph, no artifacts.
CLEAN_CHAPTER = (
    "<html xmlns=\"http://www.w3.org/1999/xhtml\"><head><title>t</title></head>"
    "<body><p>Clean body.</p></body></html>")
_CONTAINER = ("<?xml version=\"1.0\"?>\n<container version=\"1.0\" "
              "xmlns=\"urn:oasis:names:tc:opendocument:xmlns:container\">"
              "<rootfiles><rootfile full-path=\"content.opf\" "
              "media-type=\"application/oebps-package+xml\"/></rootfiles>"
              "</container>")


def build_epub(path: Path, chapter: str = CLEAN_CHAPTER, *, corrupt: bool = False,
                extra: bytes | None = None) -> Path:
    """Write a minimal EPUB fixture (mimetype + container + OPF + one chapter).

    Mimetype is stored uncompressed first (the EPUB rule); the rest deflate
    (the default writer compression) so ordering/compression preservation is
    observable. ``corrupt`` writes garbage bytes; ``extra`` adds a non-xhtml
    entry that must survive repair byte-identical.
    """
    if corrupt:
        path.write_bytes(b"this is not a zip archive, just bytes")
        return path
    opf = ("<?xml version=\"1.0\"?>\n<package xmlns=\"http://www.idpf.org/2007/opf\" "
           "version=\"3.0\"><manifest><item id=\"c1\" href=\"ch1.xhtml\" "
           "media-type=\"application/xhtml+xml\"/></manifest>"
           "<spine><itemref idref=\"c1\"/></spine></package>")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", _CONTAINER)
        z.writestr("content.opf", opf)
        if extra is not None:
            z.writestr("OEBPS/style.css", extra)
        z.writestr("ch1.xhtml", chapter)
    return path


def no_epubcheck(monkeypatch):
    """Force the epubcheck probe to report unavailable (deterministic tests).

    Patches repair's own reference — _epubcheck_count resolves run_epubcheck
    from this module's globals at call time (the test_corpus_verify B77
    lesson: patch the module's reference, not the shared stdlib/shutil).
    """
    monkeypatch.setattr(rp, "run_epubcheck", lambda path, **kw: (False, [], []))


def fake_epubcheck(monkeypatch, counts: list[int]):
    """Fake probe returning one ERROR/FATAL count per consecutive call.

    Each call returns ``counts[i]`` fake ERROR lines (last value repeats
    once exhausted). Makes the before/after count propagation observable
    without the real binary.
    """
    calls = {"n": 0}

    def probe(path, **kw):
        i = min(calls["n"], len(counts) - 1)
        calls["n"] += 1
        return True, [], [f"ERROR({i})"] * counts[i]

    monkeypatch.setattr(rp, "run_epubcheck", probe)


def fake_make_epub(monkeypatch, *, result: bool = True,
                    write: bytes | None = None,
                    captured: list[dict] | None = None):
    """Replace the repair module's ``make_epub`` seam (roadmap 74 tests).

    Records every call as ``{"md", "epub", "kw"}`` in ``captured`` and
    writes ``write`` bytes to the target EPUB when given. The repair code
    resolves ``make_epub`` from this module's globals at call time, so
    patching ``rp.make_epub`` intercepts the rebuild path (the
    no_epubcheck convention).
    """
    def fake(md_file, epub_file, **kw):
        if captured is not None:
            captured.append({"md": md_file, "epub": epub_file, "kw": kw})
        if write is not None:
            epub_file.write_bytes(write)
        return result, []
    monkeypatch.setattr(rp, "make_epub", fake)
