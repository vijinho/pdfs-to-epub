"""Regression tests for the B1/B2/B3 audit fixes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from helpers import fake_hw, no_conda, no_epubs, touch_pdf
from helpers import settings_file as mk_settings_file

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.cleanup import delete_intermediate_markdown
from pdfs_to_epub.cli import main as cli_main


def test_cleanup_never_rmdirs_parents(tmp_path):
    """B3: parents are pre-existing folders — never rmdir'd."""
    sub = tmp_path / "out" / "sub"
    stem = sub / "book"
    stem.mkdir(parents=True)
    md = stem / "book.md"
    md.write_text("# done\n")
    # pre-existing empty parent, plus its parent
    (tmp_path / "out" / "pre-existing").mkdir()
    assert delete_intermediate_markdown([md]) == 1
    assert not md.exists()
    assert stem.exists() is False  # the stem folder was rmdir'd
    assert (tmp_path / "out" / "sub").exists()  # parent survives
    assert (tmp_path / "out" / "pre-existing").exists()


def test_cli_epub_rebuild_when_md_exists_epub_missing(monkeypatch, tmp_path, capsys):
    """B2: md exists but epub missing → EPUB regenerated, OCR not re-run."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    md = out_dir / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("# done\n")
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(src / "book.pdf"), "done")

    called = []
    def spy(pdf, source, output, *a, **k):
        called.append(pdf)
        return {"status": "skipped", "rel_path": "book.pdf", "stem": "book",
                "md_file": str(md), "epub_file": str(out_dir / "book" / "book.epub"),
                "already_converted": True}
    monkeypatch.setattr(pipeline, "process_pdf", spy)
    settings = mk_settings_file(tmp_path)
    rc = cli_main(["--json", "--settings", str(settings), str(src), str(out_dir)])
    import json
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert called == []  # OCR never re-run
    assert data["skipped"] == 0
    assert data["converted"] == 1  # EPUB rebuilt
    assert data["per_pdf"][0]["status"] == "epub-rebuilt"
    # Per-file epub outcome present for rebuild files too.
    assert data["per_pdf"][0]["epub"] in ("built", "failed", "skipped", "pending")


def test_cli_skips_when_md_and_epub_exist(monkeypatch, tmp_path, capsys):
    """B2: md + epub present → full skip (process_pdf never called)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    md = out_dir / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("# done\n")
    (out_dir / "book" / "book.epub").write_bytes(b"epub")
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(src / "book.pdf"), "done")

    def boom(*a, **k):
        raise AssertionError("process_pdf must not be called")
    monkeypatch.setattr(pipeline, "process_pdf", boom)
    settings = mk_settings_file(tmp_path)
    rc = cli_main(["--json", "--settings", str(settings), str(src), str(out_dir)])
    import json
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["skipped"] == 1
    assert data["converted"] == 0


def test_gui_flat_layout_namespaces_by_parent(monkeypatch, tmp_path):
    """B1: same-stem PDFs in different subfolders get distinct markdown paths."""
    from helpers import load_gui_module, qapp
    g = load_gui_module()
    qapp()
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "other").mkdir()
    pdf_a = touch_pdf(src / "sub" / "book.pdf")
    pdf_b = touch_pdf(src / "other" / "book.pdf")
    worker = g.ConversionWorker([pdf_a, pdf_b], tmp_path / "out", {"parallel": 1, "dpi": 96, "keep_markdown": True})
    ma = worker._md_path_for(pdf_a)
    mb = worker._md_path_for(pdf_b)
    assert ma != mb
    assert ma.parent.parent == tmp_path / "out" / "sub"
    assert mb.parent.parent == tmp_path / "out" / "other"
    assert worker._ocr_out_dir(pdf_a) == tmp_path / "out" / "sub"
    assert worker._ocr_out_dir(pdf_b) == tmp_path / "out" / "other"
