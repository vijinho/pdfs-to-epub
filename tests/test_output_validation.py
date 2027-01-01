"""E4 — output path validation: resolve_output_dir, find_pdfs symlink-skip, containment."""

import logging
from pathlib import Path

import pytest
from helpers import touch_pdf as _touch

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.pipeline import (
    find_pdfs,
    process_pdf,
    resolve_output_dir,
)

# ── resolve_output_dir: default branch ────────────────────────────────────────

def test_default_output_resolves_inside_source(tmp_path):
    """Tests default output resolves inside source."""
    src = tmp_path / "pdfs"
    src.mkdir()
    out = resolve_output_dir(None, src, explicit=False)
    assert out == src.resolve() / "output"


def test_default_output_refuses_system_source(tmp_path, monkeypatch):
    # source itself is (a monkeypatched) system dir → output must refuse
    """Tests default output refuses system source."""
    monkeypatch.setattr(pipeline, "SYSTEM_DIRS", (tmp_path,))
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir(None, tmp_path, explicit=False)


def test_default_output_refuses_root_source():
    """Tests default output refuses root source."""
    with pytest.raises(ValueError):
        resolve_output_dir(None, Path("/"), explicit=False)


# ── resolve_output_dir: explicit branch ───────────────────────────────────────

def test_explicit_absolute_path_resolves(tmp_path):
    """Tests explicit absolute path resolves."""
    out = resolve_output_dir(tmp_path / "out", tmp_path, explicit=True)
    assert out == tmp_path / "out"


def test_explicit_rel_path_resolves_against_cwd(tmp_path, monkeypatch):
    """Tests explicit rel path resolves against cwd."""
    monkeypatch.chdir(tmp_path)
    out = resolve_output_dir("rel-out", tmp_path, explicit=True)
    assert out == tmp_path / "rel-out"


def test_explicit_tilde_expansion(tmp_path, monkeypatch):
    """Tests explicit tilde expansion."""
    monkeypatch.setenv("HOME", str(tmp_path))
    out = resolve_output_dir("~/out", tmp_path, explicit=True)
    assert out == tmp_path / "out"


def test_explicit_dotdot_resolves(tmp_path):
    """Tests explicit dotdot resolves."""
    out = resolve_output_dir(tmp_path / "a" / ".." / "b", tmp_path, explicit=True)
    assert out == tmp_path / "b"


def test_explicit_refuses_system_paths():
    """Tests explicit refuses system paths."""
    for raw in ("/etc", "/etc/pdfs-to-epub", "/usr/local/x", "/var/log", "/boot/efi", "/sys/class", "/proc/meminfo"):
        with pytest.raises(ValueError, match="system path"):
            resolve_output_dir(raw, Path.cwd(), explicit=True)


def test_explicit_refuses_root_path():
    """Tests explicit refuses root path."""
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir("/", Path.cwd(), explicit=True)


def test_explicit_refuses_symlink_escaping_into_system_root(tmp_path, monkeypatch):
    """Tests explicit refuses symlink escaping into system root."""
    system_root = tmp_path / "system"
    system_root.mkdir()
    link = tmp_path / "link"
    link.symlink_to(system_root)
    monkeypatch.setattr(pipeline, "SYSTEM_DIRS", (system_root,))
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir(link / "out", tmp_path, explicit=True)


def test_explicit_symlink_to_nonsystem_resolves(tmp_path, monkeypatch):
    """Tests explicit symlink to nonsystem resolves."""
    real = tmp_path / "real-output"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    out = resolve_output_dir(link / "out", tmp_path, explicit=True)
    assert out == real / "out"


# ── find_pdfs: symlinked directories are skipped ─────────────────────────────

def test_find_pdfs_skips_symlinked_dirs(tmp_path, caplog):
    """Tests find pdfs skips symlinked dirs."""
    real = tmp_path / "real"
    real.mkdir()
    _touch(real / "a.pdf")
    link = tmp_path / "link"
    link.symlink_to(real)
    with caplog.at_level(logging.INFO, logger="pdfs_to_epub.pipeline"):
        found = find_pdfs(tmp_path)
    assert found == [real / "a.pdf"]
    assert "symlinked directory" in caplog.text


def test_find_pdfs_keeps_symlinked_files(tmp_path):
    """Tests find pdfs keeps symlinked files."""
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    target = _touch(real_dir / "b.pdf")
    link_file = tmp_path / "link.pdf"
    link_file.symlink_to(target)
    found = find_pdfs(tmp_path)
    assert link_file in found


# ── pipeline/CLI-level enforcement ────────────────────────────────────────────

def test_process_pdf_refuses_system_output(tmp_path):
    """Tests process pdf refuses system output."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = _touch(src / "a.pdf")
    with pytest.raises(ValueError, match="system path"):
        process_pdf(pdf, src, Path("/etc"), 1, 96, 1, True)


def test_check_inside_refuses_escape(tmp_path):
    """Tests check inside refuses escape."""
    with pytest.raises(ValueError, match="escapes"):
        pipeline._check_inside(tmp_path / "outside" / "x", tmp_path / "inside", "label")


def test_cli_refuses_system_output(tmp_path, capsys):
    """Tests cli refuses system output."""
    from pdfs_to_epub.cli import main

    src = tmp_path / "src"
    src.mkdir()
    _touch(src / "a.pdf")
    rc = main([str(src), "/etc/pdfs-to-epub-test"])
    assert rc == 1
    assert "refusing" in capsys.readouterr().err.lower()


def test_src_tree_is_not_system():
    """Paths with a "src" ancestor are workspace trees, not system paths."""
    assert pipeline._is_system(Path("/usr/local/src/pdfs-to-epub/output")) is False
    assert pipeline._is_system(Path("/etc/pdfs-to-epub/output")) is True


def test_explicit_src_tree_resolves(tmp_path, monkeypatch):
    """Explicit output inside a src tree is accepted."""
    monkeypatch.setenv("HOME", str(tmp_path))
    out = pipeline.resolve_output_dir("/usr/local/src/p/output", tmp_path, explicit=True)
    assert out == Path("/usr/local/src/p/output")


def test_mnt_storage_refused_even_under_src():
    """Paths under /mnt are refused regardless of a src ancestor."""
    assert pipeline._is_system(Path("/mnt/data/pdfs-to-epub/output")) is True
    assert pipeline._is_system(Path("/mnt/src/pdfs-to-epub/output")) is True
    assert pipeline._is_system(Path("/mnt/output")) is True


# ── resolve_output_dir: /mnt opt-in (roadmap 133) ─────────────────────────────

def test_mount_output_refused_without_opt_in(tmp_path):
    """Default refusal unchanged: an explicit /mnt output is refused when
    the opt-in is off — the refusal the opt-in relaxes is the pre-existing
    system-path check."""
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir("/mnt/nas/books-out", tmp_path, explicit=True)


def test_mount_output_accepted_with_opt_in():
    """The opt-in accepts an explicitly named /mnt output — the resolved
    path is returned unchanged (no mkdir, no existence requirement; the
    path need not exist at resolve time). /mnt itself is the mount root
    and is accepted as a named output too."""
    out = resolve_output_dir("/mnt/nas/books-out", Path.cwd(), explicit=True,
                             allow_mount=True)
    assert out == Path("/mnt/nas/books-out")
    assert resolve_output_dir("/mnt", Path.cwd(), explicit=True,
                              allow_mount=True) == Path("/mnt")


def test_opt_in_does_not_widen_beyond_mnt(tmp_path):
    """The opt-in accepts only the /mnt tree — other system directories
    and root keep refusing even with allow_mount set (the refusal is
    narrowed to the mount, never lifted project-wide)."""
    for raw in ("/etc/pdfs-out", "/usr/local/out", "/var/log/out", "/"):
        with pytest.raises(ValueError, match="system path"):
            resolve_output_dir(raw, tmp_path, explicit=True, allow_mount=True)


def test_opt_in_requires_the_resolved_path_to_stay_inside_mnt(tmp_path, monkeypatch):
    """A /mnt path whose resolution escapes the mount (a symlink pointing
    into a system directory) is still refused — the opt-in validates the
    RESOLVED path stays inside /mnt, so a link cannot smuggle the output
    into a system directory."""
    monkeypatch.setattr(pipeline, "_resolve_real", lambda p: Path("/usr/share/out"))
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir("/mnt/link/out", tmp_path, explicit=True, allow_mount=True)


def test_opt_in_does_not_touch_the_default_branch(tmp_path):
    """The default <source>/output branch keeps its unconditional refusal —
    a source under /mnt still refuses even with allow_mount set (the opt-in
    covers explicitly named outputs only; the CUDA-box workaround names the
    output itself)."""
    with pytest.raises(ValueError, match="system path"):
        resolve_output_dir(None, Path("/mnt/src"), explicit=False, allow_mount=True)


def test_is_mount_path_boundary():
    """_is_mount_path: /mnt itself and anything nested under it; /mntx is
    a prefix lookalike, not inside the mount (directory boundary, not
    string prefix)."""
    assert pipeline._is_mount_path(Path("/mnt")) is True
    assert pipeline._is_mount_path(Path("/mnt/nas/books")) is True
    assert pipeline._is_mount_path(Path("/mntx")) is False
    assert pipeline._is_mount_path(Path("/usr/share")) is False
