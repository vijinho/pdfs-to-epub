"""End-to-end tests for the console script's main() — without invoking OCR.

process_pdf / _activate_conda / _make_epub_bg / hardware_json are monkeypatched
out; everything else (argparse, settings, JSON output, progress tracking,
keep_markdown deletion, window logic) runs for real.
"""

import json

import pytest
from helpers import fake_hw, no_conda, no_epubs, touch_pdf
from helpers import settings_file as mk_settings_file

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.cli import main


@pytest.fixture
def fake_pdf(tmp_path):
    src = tmp_path / "src"
    src.mkdir()

    def _mk(name):
        return touch_pdf(src / name)

    return _mk


@pytest.fixture
def settings_file(tmp_path):
    return mk_settings_file(tmp_path)


def fake_process_factory(md, tmp_path):
    def fake_process(pdf, source, output, *a, **k):
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": md.parent.name + ".pdf", "stem": md.parent.name,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}
    return fake_process


def test_dry_run_json_summary(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    fake_pdf("b.pdf")
    rc = main(["--dry-run", "--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["total"] == 2
    assert data["converted"] == 0
    assert data["failed"] == 0
    assert len(data["per_pdf"]) == 2
    assert all(p["status"] == "pending" for p in data["per_pdf"])
    assert data["failures"] == []


def test_converted_path_writes_progress_and_json(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["converted"] == 1
    assert data["skipped"] == 0
    assert data["per_pdf"][0]["status"] == "converted"
    # progress file records done
    from pdfs_to_epub.progress import load_progress
    recorded = load_progress(out_dir)
    assert list(recorded.values()) == ["done"]


def test_failed_path_records_failure(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("broken.pdf")

    def fake_process(pdf, source, output, *a, **k):
        return {"status": "failed", "rel_path": "broken.pdf", "stem": "broken",
                "md_file": str(tmp_path / "broken.md"), "epub_file": str(tmp_path / "broken.epub"),
                "already_converted": False, "error": "OCR boom"}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["failed"] == 1
    assert data["failures"][0]["error"] == "OCR boom"
    from pdfs_to_epub.progress import load_progress
    assert list(load_progress(tmp_path / "out").values()) == ["failed"]


def test_skip_path_does_not_call_process(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("done.pdf")
    out_dir = tmp_path / "out"

    # Existing progress entry → skipped before process_pdf is ever called
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(tmp_path / "src" / "done.pdf"), "done")

    def boom(*a, **k):
        raise AssertionError("process_pdf must not be called for done PDFs")

    monkeypatch.setattr(pipeline, "process_pdf", boom)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["skipped"] == 1
    assert data["converted"] == 0


def test_keep_markdown_true_keeps_files(monkeypatch, fake_pdf, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("keep.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "keep" / "keep.md"
    settings_f = mk_settings_file(tmp_path, "parallel: 1\nkeep_markdown: true\n")

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    main(["--json", "--settings", str(settings_f), str(tmp_path / "src"), str(out_dir)])
    capsys.readouterr()
    assert md.exists()


def test_keep_markdown_false_deletes_generated_files(monkeypatch, fake_pdf, tmp_path, capsys):
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("del.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "del" / "del.md"
    settings_f = mk_settings_file(tmp_path, "parallel: 1\nkeep_markdown: false\n")

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    main(["--json", "--settings", str(settings_f), str(tmp_path / "src"), str(out_dir)])
    capsys.readouterr()
    assert not md.exists()


def test_version():
    # Real: prints the version from package metadata without touching conda/GPU
    import subprocess
    result = subprocess.run(
        ["python3", "-m", "pdfs_to_epub.cli", "--version"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "pdfs-to-epub" in result.stdout
