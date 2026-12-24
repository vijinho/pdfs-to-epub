"""E4 — output path validation: resolve_output_dir, find_pdfs symlink-skip, containment."""

import logging
from pathlib import Path

import pytest

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.pipeline import (
    epub_path_for,
    find_pdfs,
    process_pdf,
    resolve_output_dir,
)

# ── resolve_output_dir: default branch ────────────────────────────────────────

def test_default_output_resolves_inside_source(tmp_path):
    src = tmp_path / "pdfs"
    src.mkdir()
    out = resolve_output_dir(None, src, explicit=False)
    assert out == src.resolve() / "output"


def test_default_output_refuses_system_source(tmp_path, monkeypatch):
    # source itself is (a monkeypatched) system dir → output must refuse
    monkeypatch.setattr(pipeline, "SYSTEM_DIRS", (tmp_path,))
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir(None, tmp_path, explicit=False)


def test_default_output_refuses_root_source():
    with pytest.raises(ValueError):
        resolve_output_dir(None, Path("/"), explicit=False)


# ── resolve_output_dir: explicit branch ───────────────────────────────────────

def test_explicit_absolute_path_resolves(tmp_path):
    out = resolve_output_dir(tmp_path / "out", tmp_path, explicit=True)
    assert out == tmp_path / "out"


def test_explicit_rel_path_resolves_against_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = resolve_output_dir("rel-out", tmp_path, explicit=True)
    assert out == tmp_path / "rel-out"


def test_explicit_tilde_expansion(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    out = resolve_output_dir("~/out", tmp_path, explicit=True)
    assert out == tmp_path / "out"


def test_explicit_dotdot_resolves(tmp_path):
    out = resolve_output_dir(tmp_path / "a" / ".." / "b", tmp_path, explicit=True)
    assert out == tmp_path / "b"


def test_explicit_refuses_system_paths():
    for raw in ("/etc", "/etc/pdfs-to-epub", "/usr/local/x", "/var/log", "/boot/efi", "/sys/class", "/proc/meminfo"):
        with pytest.raises(ValueError, match="system path"):
            resolve_output_dir(raw, Path.cwd(), explicit=True)


def test_explicit_refuses_root_path():
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir("/", Path.cwd(), explicit=True)


def test_explicit_refuses_symlink_escaping_into_system_root(tmp_path, monkeypatch):
    system_root = tmp_path / "system"
    system_root.mkdir()
    link = tmp_path / "link"
    link.symlink_to(system_root)
    monkeypatch.setattr(pipeline, "SYSTEM_DIRS", (system_root,))
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir(link / "out", tmp_path, explicit=True)


def test_explicit_symlink_to_nonsystem_resolves(tmp_path, monkeypatch):
    real = tmp_path / "real-output"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    out = resolve_output_dir(link / "out", tmp_path, explicit=True)
    assert out == real / "out"


# ── find_pdfs: symlinked directories are skipped ─────────────────────────────

def test_find_pdfs_skips_symlinked_dirs(tmp_path, caplog):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.pdf").write_bytes(b"%PDF-1.4")
    link = tmp_path / "link"
    link.symlink_to(real)
    with caplog.at_level(logging.INFO, logger="pdfs_to_epub.pipeline"):
        found = find_pdfs(tmp_path)
    assert found == [real / "a.pdf"]
    assert "symlinked directory" in caplog.text


def test_find_pdfs_keeps_symlinked_files(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    target = real_dir / "b.pdf"
    target.write_bytes(b"%PDF-1.4")
    link_file = tmp_path / "link.pdf"
    link_file.symlink_to(target)
    found = find_pdfs(tmp_path)
    assert link_file in found


def test_find_pdfs_sorted_and_case_insensitive(tmp_path):
    (tmp_path / "b.PDF").write_bytes(b"%PDF-1.4")
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
    found = find_pdfs(tmp_path)
    assert [p.name for p in found] == ["a.pdf", "b.PDF"]


# ── pipeline/CLI-level enforcement ────────────────────────────────────────────

def test_process_pdf_refuses_system_output(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError, match="system path"):
        process_pdf(pdf, src, Path("/etc"), 1, 96, 1, 1, True)


def test_epub_path_default_next_to_pdf(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    out = epub_path_for(pdf, src, tmp_path / "out", explicit_output=False)
    assert out == src / "a.epub"


def test_check_inside_refuses_escape(tmp_path):
    with pytest.raises(ValueError, match="escapes"):
        pipeline._check_inside(tmp_path / "outside" / "x", tmp_path / "inside", "label")


def test_cli_refuses_system_output(tmp_path, capsys):
    from pdfs_to_epub.cli import main

    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(b"%PDF-1.4")
    rc = main([str(src), "/etc/pdfs-to-epub-test"])
    assert rc == 1
    assert "refusing" in capsys.readouterr().err.lower()
