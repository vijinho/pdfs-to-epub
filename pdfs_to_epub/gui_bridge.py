"""CLI-args → settings.yml bridge for GUI launches (roadmap 23).

Purpose: the GUI ignores argv entirely (no argparse / sys.argv reads in
pdfs-to-epub-gui.py or gui/), so settings.yml is the only channel that
reaches it. When the GUI is launched via `pdfs-to-epub.sh --gui <cli args>`
(or `launch-gui.sh <cli args>`), launch-gui.sh hands every non-GUI flag and
positional argument to this module, which maps the mappable CLI flags onto
settings keys and merge-writes them into the resolved settings.yml before
the GUI launches. Unmappable CLI-only flags (--pages, --force-ocr,
--benchmark, --json, --watch, --cleanup, …) warn once and are ignored.

The write is persistent — values also apply to later plain GUI launches
(user-facing: docs/user/user-guide.md §Desktop GUI; schema: docs/user/settings.md).
Only the passed keys are written; fonts/theme and every other existing key
survive (merge-write via settings.py's raw helpers, same pattern as
persist_backend).

Usage:
    python -m pdfs_to_epub.gui_bridge --dpi 300 --window default
"""

from __future__ import annotations

import argparse
import sys
from functools import partial
from pathlib import Path
from typing import Any

from .settings import _read_raw, _resolve_settings_path, _write_raw
from .validation import (
    check_dpi,
    check_lang,
    check_max_hours,
    check_max_size,
    check_page_bound,
    check_parallel,
)
from .window_hours import WINDOWS

# CLI window name → settings keys to write. Derived from window_hours.WINDOWS
# (the single owner — cohesion pass step 8): every window starts at midnight,
# so its end hour becomes stop_hour; an end of 24 ("off"/"none") writes only
# running_hours_enabled=False, leaving start/stop untouched so an existing
# custom window is not clobbered when the user re-enables it with a bare
# --window off.
WINDOW_SETTINGS: dict[str, dict[str, int | bool]] = {
    name: ({"running_hours_enabled": True, "start_hour": 0, "stop_hour": end}
           if end < 24 else {"running_hours_enabled": False})
    for name, end in WINDOWS.items()
}

# CLI flags that have no settings.yml counterpart (the GUI never sees them):
# reported once on stderr and ignored. Kept as argparse dests. The cap flags
# (max-hours, min/max-pages, max-size) left this list in roadmap 96 — they
# now map onto their settings keys (max_hours, min_pages, max_pages, max_size).
# Roadmap 118: --jobs joined them — the `jobs` settings key now exists.
CLI_ONLY_FLAGS = (
    "pages", "force_ocr", "fresh", "files_from", "inbox", "inbox_wait",
    "reconvert", "reconvert_reason",
    "retries",
    "consensus", "layout", "lm_correct",
    "benchmark", "bench_report", "order",
    "corpus_verify", "pattern_review", "pattern_apply", "fix_markdown", "fix_epub", "rebuild",
    "undo", "backup", "no_backup", "no_epubcheck",
    # Roadmap 135/147: the repair-mode modifier stays CLI-only here — the GUI
    # repair dialog carries its own mode-gated checkbox (roadmap 147), but a
    # bridge launch still reports the flag as ignored (the dialog knob is not
    # driven by a launch-time CLI flag; no settings key — transient per run).
    "plain_markdown",
    # Roadmap 128: the copy-back mode is fleet-ops CLI-only — the GUI never
    # launches a merge; every --copy-back* dest warns once and is ignored.
    "copy_back", "copy_back_layout", "copy_back_library", "copy_back_map",
    "copy_back_marker", "copy_back_matcher", "copy_back_output",
    "copy_back_resolver", "copy_back_source", "copy_back_stage",
    "copy_back_staging",
    "json", "verbose", "version", "dry_run", "setup", "info", "list_backends",
    "watch", "check", "cleanup", "cleanup_dry_run", "snapshot", "verify",
    "verify_restore", "lock", "gui",
    # Roadmap 150: the inline EPUB handoff is CLI-only — the GUI worker
    # already launches each book's EPUB the moment its Markdown is final
    # (roadmap 136, its own path), so the flag is a no-op there and warns
    # once as ignored.
    "epub_inline",
)


def _build_parser() -> argparse.ArgumentParser:
    """Mirror of the CLI flag surface (cli.py) for parse_known_args.

    Every value stays a string (no type= converters) so an invalid value
    becomes a warn-and-skip inside map_cli_args() instead of an argparse
    SystemExit — the GUI must still launch with the valid flags intact.
    --window defaults to None here (cli.py uses "off") so an explicit
    --window off is distinguishable from an absent flag.
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("source_dir", nargs="?", default=None)
    parser.add_argument("output_dir", nargs="?", default=None)
    parser.add_argument("--gui", action="store_true")
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--allow-mount-output", action="store_true")
    parser.add_argument("--backup", "-k", nargs="?", const="", default=None)
    parser.add_argument("--benchmark", "-b", nargs="?", const="", default=None)
    parser.add_argument("--bench-report", "-B", nargs="?", const="", default=None)
    parser.add_argument("--calibre", "-c", action="store_true")
    parser.add_argument("--check", "-C", action="store_true")
    parser.add_argument("--cleanup", "-u", action="store_true")
    parser.add_argument("--cleanup-dry-run", "-U", action="store_true")
    parser.add_argument("--consensus", "-n", action="store_true")
    # No short aliases — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there). Roadmap 128: the copy-back
    # mode is fleet-ops CLI-only — every --copy-back* dest is reported once
    # and ignored (the GUI never launches a merge).
    parser.add_argument("--copy-back", action="store_true")
    parser.add_argument("--copy-back-layout", default=None)
    parser.add_argument("--copy-back-library", default=None)
    parser.add_argument("--copy-back-map", action="append", default=None)
    parser.add_argument("--copy-back-marker", default=None)
    parser.add_argument("--copy-back-matcher", default=None)
    parser.add_argument("--copy-back-output", default=None)
    parser.add_argument("--copy-back-resolver", default=None)
    parser.add_argument("--copy-back-source", default=None)
    parser.add_argument("--copy-back-stage", default=None)
    parser.add_argument("--copy-back-staging", default=None)
    parser.add_argument("--corpus-verify", "-q", nargs="?", const="", default=None)
    parser.add_argument("--dpi", "-d", default=None)
    parser.add_argument("--dry-run", "-D", action="store_true")
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--epub-inline", action="store_true")
    parser.add_argument("--files-from", "-F", default=None)
    parser.add_argument("--fix-epub", "-E", nargs="?", const="", default=None)
    parser.add_argument("--fix-markdown", "-a", nargs="?", const="", default=None)
    parser.add_argument("--force-ocr", "-f", action="store_true")
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--fresh", "--no-resume", action="store_true")
    parser.add_argument("--inbox", "-i", default=None)
    parser.add_argument("--inbox-wait", "-I", default=None)
    parser.add_argument("--info", "-N", action="store_true")
    parser.add_argument("--jobs", "-j", default=None)
    parser.add_argument("--json", "-J", action="store_true")
    parser.add_argument("--lang", "-l", default=None)
    parser.add_argument("--layout", "-L", action="store_true")
    parser.add_argument("--list-backends", "-g", action="store_true")
    parser.add_argument("--lm-correct", "-x", action="store_true")
    parser.add_argument("--lock", "-y", default=None)
    parser.add_argument("--max-hours", "-H", default=None)
    parser.add_argument("--max-pages", "-M", default=None)
    parser.add_argument("--max-size", "-z", default=None)
    parser.add_argument("--min-pages", "-m", default=None)
    parser.add_argument("--no-backup", "-A", action="store_true")
    parser.add_argument("--no-epubcheck", "-Z", action="store_true")
    parser.add_argument("--ocr-backend", "--backend", "-O", dest="ocr_backend", default=None)
    parser.add_argument("--on-complete", "-o", dest="on_complete", default=None)
    parser.add_argument("--order", "-G", default=None)
    parser.add_argument("--pages", "-P", default=None)
    parser.add_argument("--parallel", "-p", default=None)
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--pattern-apply", nargs="?", const="", default=None)
    parser.add_argument("--pattern-review", "-t", nargs="?", const="", default=None)
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--plain-markdown", action="store_true")
    parser.add_argument("--rebuild", "-R", action="store_true")
    parser.add_argument("--reconvert", "-K", action="store_true")
    parser.add_argument("--reconvert-reason", "-Q", action="append", default=None)
    parser.add_argument("--retries", "-r", default=None)
    parser.add_argument("--settings", "-s", default=None)
    parser.add_argument("--setup", "-S", action="store_true")
    parser.add_argument("--snapshot", "-T", action="store_true")
    parser.add_argument("--strict-epub", "-e", action="store_true")
    # No short alias — mirrors cli.py (the single-character space is
    # exhausted; see the --fresh comment there).
    parser.add_argument("--undo", nargs="?", const="", default=None)
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--verify", "-X", action="store_true")
    parser.add_argument("--verify-restore", "-Y", action="store_true")
    parser.add_argument("--version", "-V", action="store_true")
    parser.add_argument("--watch", "-W", action="store_true")
    parser.add_argument("--window", "-w", default=None)
    return parser


def map_cli_args(argv: list[str]) -> tuple[dict[str, Any], str | None, list[str]]:
    """Map CLI args onto settings keys; collect ignored items.

    Returns (overrides, settings_file, ignored) where overrides maps settings
    keys to validated values (only flags actually passed), settings_file is
    the --settings path if given (a file selector, not a settings key), and
    ignored lists human-readable notes for flags the GUI cannot use:
    CLI-only flags, unknown flags, invalid values, and the source-folder
    positional (the GUI picks its source folder in the app).
    """
    ns, unknown = _build_parser().parse_known_args(list(argv))
    overrides: dict[str, Any] = {}
    ignored: list[str] = []

    # Value-bearing flags → validated settings keys. An invalid value warns
    # and skips only its own key; the remaining flags still bridge. The
    # validators share one loop (cohesion pass step 22 / A19) — same order,
    # same ignored-message shape, same skip-own-key semantics as before.
    # Roadmap 96: the cap flags join the loop — they now have settings keys
    # (max_hours / min_pages / max_pages / max_size) instead of being
    # CLI-only. Roadmap 118: --jobs joins too (the `jobs` key); partial
    # keeps the shared one-argument call shape while naming the error "jobs".
    for key, checker in (("dpi", check_dpi), ("parallel", check_parallel),
                         ("jobs", partial(check_parallel, name="jobs")),
                         ("lang", check_lang),
                         ("max_hours", check_max_hours),
                         ("min_pages", check_page_bound),
                         ("max_pages", check_page_bound),
                         ("max_size", check_max_size)):
        value = getattr(ns, key)
        if value is not None:
            try:
                overrides[key] = checker(value)
            except ValueError as e:
                ignored.append(f"--{key.replace('_', '-')} {value} ({e})")
    if ns.ocr_backend:
        # Written verbatim, matching persist_backend() — settings validation
        # on load falls back to the default for an unknown name.
        overrides["ocr_backend"] = ns.ocr_backend
    if ns.on_complete:
        # Item 41: the hook script path is written verbatim (a missing script
        # warns at run time, never at bridge time — warn-only stance).
        overrides["on_complete"] = str(ns.on_complete)
    if ns.window is not None:
        if ns.window in WINDOW_SETTINGS:
            overrides.update(WINDOW_SETTINGS[ns.window])
        else:
            ignored.append(f"--window {ns.window} (unknown window)")

    # Boolean flags → True overrides (the CLI has no --no-* negations).
    if ns.calibre:
        overrides["calibre"] = True
    if ns.strict_epub:
        overrides["strict_epub"] = True
    if ns.allow_mount_output:
        # Roadmap 133: the /mnt output opt-in rides its settings key.
        overrides["allow_mount_output"] = True

    # Positionals follow the CLI grammar: [options] <source_dir> [output_dir].
    # The source folder has no settings key (the GUI picks it in the app);
    # the output dir maps to output_dir as an absolute path (the GUI's cwd
    # is wherever the launcher was invoked from).
    if ns.source_dir is not None:
        ignored.append(f"{ns.source_dir} (source folder — the GUI picks it in the app)")
    if ns.output_dir is not None:
        overrides["output_dir"] = str(Path(ns.output_dir).expanduser().resolve())

    # Known-but-unmappable CLI flags and anything unknown → warn once.
    # `value == ""` catches the optional-value flags passed bare (nargs="?"
    # const="": e.g. --corpus-verify / --bench-report) — falsy but present.
    for dest in CLI_ONLY_FLAGS:
        value = getattr(ns, dest, None)
        if value or value == "":
            ignored.append(f"--{dest.replace('_', '-')}")
    ignored.extend(unknown)
    return overrides, ns.settings, ignored


def bridge(argv: list[str], settings_file: str | None = None) -> None:
    """Merge-write mapped CLI args into settings.yml before the GUI launches.

    Best-effort: one stderr warning line reports everything ignored; the
    write touches only the passed keys (fonts/theme and every other key
    survive). Nothing is written when no flag maps — a GUI launch with only
    CLI-only flags leaves settings.yml untouched.
    """
    overrides, resolved_settings_file, ignored = map_cli_args(argv)
    if ignored:
        print(f"Warning: ignoring {len(ignored)} item(s) for the GUI launch: "
              f"{', '.join(ignored)}", file=sys.stderr)
    if not overrides:
        return
    path = _resolve_settings_path(settings_file or resolved_settings_file)
    raw = _read_raw(path)
    raw.update(overrides)
    _write_raw(path, raw)


def main(argv: list[str] | None = None) -> int:
    """Entry point for `python -m pdfs_to_epub.gui_bridge` — never raises (exit 0).

    The GUI launch must proceed regardless of the bridge outcome: any
    unexpected failure is reported on stderr and swallowed.
    """
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        bridge(args)
    except (Exception, SystemExit) as e:
        # SystemExit: argparse usage errors (ambiguous abbreviations) exit
        # via SystemExit — treat like any other bridge failure.
        print(f"Warning: could not bridge CLI args to settings.yml: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())