"""Live tail of `.progress.json` — a minimal TUI.

Reads the per-run progress file (written by the CLI/GUI on every status flip)
and renders a live status view: counts, per-file status, recent failures.
No external dependencies — plain ANSI escapes over a curses-free refresh loop.

Usage: `pdfs-to-epub --watch <output_dir>` (or `python -m pdfs_to_epub.viewer <output_dir>`).
"""

import sys
import time
from pathlib import Path

from .progress import load_failures, load_progress, load_timestamps

_CLEAR = "\033[2J\033[H"
_HIDE_CURSOR = "\033[?25l"
_SHOW_CURSOR = "\033[?25h"
_GREEN = "\033[32m"
_AMBER = "\033[33m"
_RED = "\033[31m"
_CYAN = "\033[36m"
_DIM = "\033[2m"
_RESET = "\033[0m"

_BAR_WIDTH = 40


def _bar(done: int, total: int) -> str:
    if total == 0:
        return "░" * _BAR_WIDTH
    filled = int(_BAR_WIDTH * done / total)
    return "█" * filled + "░" * (_BAR_WIDTH - filled)


def _short(key: str) -> str:
    """Short display name for an absolute progress key."""
    p = Path(key)
    return p.name if p.is_absolute() else key


def render(output_dir: Path, spinner: int = 0) -> None:
    """Render one frame to stdout (always ends with a newline)."""
    pdfs = load_progress(output_dir)
    failures = load_failures(output_dir)
    timestamps = load_timestamps(output_dir)

    total = len(pdfs)
    done = sum(1 for s in pdfs.values() if s == "done")
    pending = sum(1 for s in pdfs.values() if s == "pending")
    failed = sum(1 for s in pdfs.values() if s == "failed")

    failed_entries = [(k, failures.get(k, "")) for k, s in pdfs.items() if s == "failed"]

    lines = [
        _CLEAR,
        f"{_CYAN}pdfs-to-epub — live progress{_RESET}",
        f"  {output_dir}",
        "",
        f"  {_bar(done, total)}\n"
        f"  {_GREEN}{done}{_RESET} done{_DIM} / {_AMBER}{pending}{_RESET} pending{_DIM} / {_RED}{failed}{_RESET} failed{_DIM} / {total} total{_RESET}",
        "",
    ]
    if failed_entries:
        lines.append(f"  {_RED}✗ failures{_RESET}")
        for key, reason in failed_entries[:8]:
            ts = timestamps.get(key, {})
            finished = ts.get("finished_at", "")
            when = finished.replace("T", " ").replace("+00:00", "Z")[:16] if finished else ""
            lines.append(f"    {_RED}✗{_RESET} {_short(key)}{_DIM}{'  ' + when if when else ''}{_RESET}"
                         + (f"\n      {_DIM}{reason}{_RESET}" if reason else ""))
        if len(failed_entries) > 8:
            lines.append(f"    {_DIM}… and {len(failed_entries) - 8} more{_RESET}")
        lines.append("")
    if pending:
        lines.append(f"  {_AMBER}◌ in flight{_RESET}")
        for key, s in list(pdfs.items()):
            if s != "pending":
                continue
            ts = timestamps.get(key, {})
            lines.append(f"    {_AMBER}·{_RESET} {_short(key)} {_DIM}(started {ts.get('created_at', '?').replace('T', ' ')[:19]}){_RESET}")
        lines.append("")
    lines.append(f"  {_DIM}{spinner} refreshed — Ctrl-C to exit{_RESET}")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()


def watch(output_dir: Path, interval: float = 0.5, once: bool = False) -> None:
    """Render frames in a loop until Ctrl-C. `interval` seconds between frames.

    Press Ctrl-C to exit (terminal is restored on exit).
    """
    output_dir = Path(output_dir)
    sys.stdout.write(_HIDE_CURSOR)
    try:
        frame = 0
        while True:
            render(output_dir, spinner=f"frame {frame % 10}")
            frame += 1
            if once:
                return
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(_SHOW_CURSOR + "\n")


def main() -> int:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output")
    watch(output_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
