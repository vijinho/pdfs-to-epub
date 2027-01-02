"""Benchmark history rows (roadmap item 20; per-file rows item 63).

Purpose: one shared row schema plus append/load/report helpers for the
benchmark history (JSONL), so the CLI's `--benchmark` / `--bench-report`
flags and the repo-root `bench.py` harness all write the same shape. Rows
carry a `scope` marker — "run" (one row per run) or "file" (roadmap 63 — one
incremental row per completed file, so multi-day runs carry per-file timing
from the first book onward); rows predating the key read as "run".

Inputs: run statistics from the CLI or pipeline (counts, per-file durations,
wall time, failures) plus hardware probes via hardware.py.

Outputs: JSONL rows consumed by `--bench-report` (pure formatting here —
no file access) and by humans reading `benchmarks/history.jsonl`.

Pipeline position: benchmarking sits beside the conversion path — the CLI
collects a row opportunistically after a run, `bench.py` repeats runs as a
deliberate harness, and `--bench-report` only formats the history.

Usage:
    >>> from pdfs_to_epub.benchlog import build_row, append_row, load_rows
    >>> row = build_row(version="0", backend="surya", source="/s", output="/o",
    ...                 pages="all", page_count=None, pdfs=1, durations={},
    ...                 wall_seconds=1.0, total=1, converted=1, skipped=0,
    ...                 failed=0, failures=[], hw={})
    >>> append_row(Path("/tmp/h.jsonl"), row)
    >>> len(load_rows(Path("/tmp/h.jsonl")))
    1
"""

import logging
import os
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .json_utils import append_jsonl, load_jsonl

logger = logging.getLogger(__name__)

# Filename the auto-resolved history path uses (explicit PATHs win over it).
HISTORY_NAME = "history.jsonl"


def fingerprint() -> dict[str, Any]:
    """Hardware fingerprint for benchmark rows (hardware.py + platform.py).

    Returns:
        Dict with os, cores, cpu, ram_mb, vram_mb, gpu, gpu_vendor, npu,
        mlx — the machine identity a trend report groups on (best-effort
        probes; any failed probe falls back to the hardware.py defaults,
        never raises). npu/mlx are report-only accelerator state (the
        machine class the MLX win is conditional on — docs/user/surya.md §7).
    """
    from .hardware import detect_hardware
    from .platform import detect_platform

    hw = detect_hardware()
    return {
        "os": detect_platform(),
        "cores": hw["cores"],
        "cpu": hw["model"],
        "ram_mb": hw["ram_mb"],
        "vram_mb": hw["vram_mb"],
        "gpu": hw["gpu_name"],
        "gpu_vendor": hw["gpu_vendor"],
        "npu": hw.get("npu"),
        "mlx": hw.get("mlx"),
    }


def build_row(*, version: str, backend: str, source: str, output: str, pages: str,
              page_count: int | None, pdfs: int, durations: dict[str, float],
              wall_seconds: float, total: int, converted: int, skipped: int,
              failed: int, failures: list[dict[str, Any]], hw: dict[str, Any],
              iteration: int | None = None, machine: str | None = None,
              power: dict[str, Any] | None = None, scope: str = "run",
              run_id: str | None = None, jobs: int | None = None) -> dict[str, Any]:
    """Assemble one benchmark history row (pure — easy to test).

    Args:
        version: package version string.
        backend: OCR backend name used for the run.
        source/output: source tree and output dir (as strings).
        pages: requested page spec ("all" or the raw range string).
        page_count: best-effort total targeted pages (None when unknown).
        pdfs: number of PDFs in the source tree.
        durations: per-file wall-clock seconds keyed by relative PDF path.
        wall_seconds: whole-run wall time.
        total/converted/skipped/failed: run counts.
        failures: [{"pdf": rel, "error": str}] list from the run.
        hw: fingerprint() output.
        iteration: 1-based iteration number — set by bench.py only; None for
            single CLI runs (the key is present either way for a stable schema).
        machine: hostname override — defaults to socket.gethostname(); tests
            pin several "machines" without touching the environment.
        power: PowerSampler.stop() output (item 43) — mean watts + net
            seconds; None when unmeasured. When present with a usable
            total_w, the row's power section gains energy_wh and (with a
            known page_count) pages_per_kwh. The key is present either way
            for a stable schema.
        scope: "run" (the default — one row per run) or "file" (roadmap 63 —
            one incremental row per completed file; the run-end row keeps
            "run"). Rows predating the key read as "run" (readers use .get).
        run_id: roadmap 126 — one id per CLI invocation (uuid hex); every row
            the invocation writes carries it, so monitoring and post-run
            reporting can scope to "this run" instead of "ever". None for
            callers that don't supply one (the key is present either way for
            a stable schema; rows predating the key read as None).
        jobs: roadmap 137 — the run's cross-PDF thread-pool bound (the
            --jobs flag / `jobs` settings key value the run used; roadmap
            118). None for callers that don't stamp one and for rows
            predating the key (the key is present either way for a stable
            schema; readers use .get) — the roadmap-119 spike recorded the
            jobs variant by hand; this key makes the row self-describing.

    Returns:
        JSON-serializable dict — one line of the history JSONL.
    """
    return {
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "machine": machine if machine is not None else socket.gethostname(),
        "version": version,
        "backend": backend,
        "source": source,
        "output": output,
        "pages": pages,
        "page_count": page_count,
        "pdfs": pdfs,
        "durations": {str(k): round(float(v), 2) for k, v in durations.items()},
        "wall_seconds": round(float(wall_seconds), 1),
        "total": total,
        "converted": converted,
        "skipped": skipped,
        "failed": failed,
        "failures": list(failures),
        "hw": hw,
        "iteration": iteration,
        "power": _power_section(power, page_count),
        "scope": scope,
        "run_id": run_id,
        "jobs": jobs,
    }


def _power_section(power: dict[str, Any] | None, page_count: int | None) -> dict[str, Any] | None:
    """Derive the row's energy fields from sampler output (pure — testable).

    energy_wh = total_w × net_seconds / 3600; pages_per_kwh = page_count /
    (energy_wh / 1000) when a page count is known. Returns None when no
    usable total_w was measured — the row's power key stays present either
    way (stable schema; rows predating item 43 simply lack the key, and
    readers use .get()).
    """
    if not power or not power.get("total_w"):
        return None
    try:
        total_w = float(power["total_w"])
        seconds = float(power.get("seconds") or 0)
    except (TypeError, ValueError):
        return None
    energy_wh = total_w * seconds / 3600.0
    section = {
        "cpu_w": power.get("cpu_w"),
        "gpu_w": power.get("gpu_w"),
        "total_w": round(total_w, 1),
        "seconds": round(seconds, 1),
        "source": power.get("source", ""),
        "energy_wh": round(energy_wh, 2),
    }
    if page_count and energy_wh > 0:
        section["pages_per_kwh"] = round(page_count / (energy_wh / 1000.0), 1)
    return section


def find_repo_root(start: Path) -> Path | None:
    """Walk up from `start` looking for pyproject.toml (the repo-root marker).

    Returns:
        The first ancestor (or `start` itself) containing pyproject.toml,
        or None when no ancestor has one.
    """
    p = Path(start).resolve()
    for candidate in (p, *p.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return None


def resolve_history_path(explicit: str | Path | None = None, output_dir: Path | None = None,
                         repo_root: Path | None = None) -> Path:
    """Resolve the benchmark-history JSONL path (roadmap 20 priority order).

    Priority: explicit PATH > `<repo_root>/benchmarks/history.jsonl` (repo
    root auto-detected via pyproject adjacency when not given) >
    `<output_dir>/history.jsonl` > `<cwd>/benchmarks/history.jsonl`.

    An explicit PATH that is an existing directory (or ends with a path
    separator) gets HISTORY_NAME appended — directories mean "keep the
    default filename, change the location".
    """
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_dir() or str(explicit).endswith(("/", os.sep)):
            return p / HISTORY_NAME
        return p
    root = repo_root if repo_root is not None else find_repo_root(Path(__file__).resolve().parent)
    if root is not None:
        # Repo checkout: the tracked repo-root history wins over the output dir.
        return root / "benchmarks" / HISTORY_NAME
    if output_dir is not None:
        # Not a checkout: keep the history beside the run's output folder.
        return Path(output_dir) / HISTORY_NAME
    # No repo and no output dir — fall back to the working directory.
    return Path.cwd() / "benchmarks" / HISTORY_NAME


def append_row(path: Path, row: dict[str, Any]) -> None:
    """Append one row as a JSON line, creating parent folders as needed."""
    append_jsonl(path, row, mkdir=True)


def record_history_row(*, version: str, backend: str, source: str,
                       output_dir: Path, pdfs: list[Path], pages: str,
                       page_range: list[int] | None = None,
                       durations: dict[str, float], wall_seconds: float,
                       total: int, converted: int, skipped: int, failed: int,
                       failures: list[dict[str, Any]], power: dict[str, Any] | None = None,
                       explicit: str | Path | None = None,
                       run_id: str | None = None, jobs: int | None = None) -> Path:
    """Resolve the history path, build one row, append it; return the path.

    The shared collection flow (cohesion pass step 13): the CLI's
    --benchmark tail and the GUI worker's row write differ only in the
    explicit-path and page-range arguments and in their error policies —
    the path resolution, row build, and append are identical. Callers keep
    their own gate, their page-range semantics, and whether a failure
    propagates or is logged. run_id (roadmap 126) stamps the row with the
    invocation's id; jobs (roadmap 137) records the run's cross-PDF
    thread-pool bound. Raises whatever the underlying calls raise.
    """
    hist = resolve_history_path(explicit=explicit, output_dir=output_dir)
    row = build_row(
        version=version, backend=backend, source=source, output=str(output_dir),
        pages=pages, page_count=page_count_for(pdfs, page_range),
        pdfs=len(pdfs), durations=durations, wall_seconds=wall_seconds,
        total=total, converted=converted, skipped=skipped, failed=failed,
        failures=failures, hw=fingerprint(), power=power, run_id=run_id,
        jobs=jobs,
    )
    append_row(hist, row)
    return hist


def record_file_row(*, version: str, backend: str, source: str,
                    output_dir: Path, pdf: Path, rel: str, seconds: float,
                    pages: str = "all", hw: dict[str, Any] | None = None,
                    explicit: str | Path | None = None,
                    run_id: str | None = None) -> Path:
    """Resolve the history path, build one per-file row, append it; return the path.

    Roadmap 63: the incremental counterpart of record_history_row — one row
    per completed file (scope "file", pdfs=1, the file's duration in both
    durations and wall_seconds) so a multi-day run carries per-file timing
    from the first book onward and a crash loses only the in-flight file.
    page_count probes the single PDF best-effort (pdfinfo.pdf_page_count —
    None when unreadable; the duration still records). No power section: the
    sampler is run-level (item 43), so per-file rows carry timing only.
    run_id (roadmap 126) stamps the row with the invocation's id. The caller
    keeps the error policy — the CLI's per-file seam logs and continues,
    never failing the run.
    """
    from .pdfinfo import pdf_page_count

    hist = resolve_history_path(explicit=explicit, output_dir=output_dir)
    row = build_row(
        version=version, backend=backend, source=source, output=str(output_dir),
        pages=pages, page_count=pdf_page_count(pdf),
        pdfs=1, durations={rel: seconds}, wall_seconds=seconds,
        total=1, converted=1, skipped=0, failed=0, failures=[],
        hw=hw if hw is not None else fingerprint(),
        iteration=None, scope="file", run_id=run_id,
    )
    append_row(hist, row)
    return hist


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Load JSONL rows best-effort: blank and malformed lines are skipped."""
    try:
        return load_jsonl(path)
    except OSError:
        # Unreadable/missing history — report empty, never raise.
        logger.debug("history unreadable: %s", path, exc_info=True)
        return []


def jobs_recommendation(rows: list[dict[str, Any]], machine: str | None,
                        current_jobs: int) -> str | None:
    """Recommend this machine's measured best jobs value (roadmap 148).

    Pure function over benchmark-history rows (the caller loads them with
    load_rows). Candidate rows: this machine's (exact hostname match — the
    row's machine identity, the same one build_row stamps) with a usable
    jobs (int >= 1), wall_seconds (> 0), and pdfs (> 0). Wall times only
    compare within one corpus size — the most frequent pdfs count across
    the candidates (ties: the smaller corpus — deterministic) — so a jobs
    sweep over the same corpus wins over unrelated runs. The jobs value
    with the lowest mean wall time (averaged over iterations) is recommended
    when at least two distinct jobs values were measured and it differs from
    current_jobs; otherwise None (thin history, one variant, or the current
    value already the best — no news). Guidance, never a clamp (the
    roadmap-119 stance: measured data informs, it does not switch); the
    message carries no internal item references (the CLI log convention).
    """
    cand: list[dict[str, Any]] = []
    for row in rows:
        if machine is not None and row.get("machine") != machine:
            continue
        jobs = row.get("jobs")
        if not isinstance(jobs, int) or isinstance(jobs, bool) or jobs < 1:
            continue
        try:
            wall = float(row.get("wall_seconds") or 0)
            pdfs = int(row.get("pdfs") or 0)
        except (TypeError, ValueError):
            continue
        if wall <= 0 or pdfs <= 0:
            continue
        cand.append({"jobs": jobs, "wall": wall, "pdfs": pdfs})
    if len(cand) < 2:
        return None

    # Corpus guard: wall times only compare within one corpus size — the
    # most frequent pdfs count; ties break to the smaller corpus so the
    # choice is deterministic over the row order.
    counts: dict[int, int] = {}
    for c in cand:
        counts[c["pdfs"]] = counts.get(c["pdfs"], 0) + 1
    top_pdfs = min(counts, key=lambda n: (-counts[n], n))

    # Mean wall per jobs value within the corpus group (iteration averaging).
    walls: dict[int, list[float]] = {}
    for c in cand:
        if c["pdfs"] == top_pdfs:
            walls.setdefault(c["jobs"], []).append(c["wall"])
    if len(walls) < 2:
        return None  # one measured variant — nothing to compare

    means = {j: sum(w) / len(w) for j, w in walls.items()}
    best = min(means, key=lambda j: means[j])
    if best == current_jobs:
        return None  # the current value is already the measured best
    if current_jobs in means:
        return (f"NOTE: this machine's benchmark history measured jobs={best} "
                f"fastest ({means[best]:.0f}s mean vs {means[current_jobs]:.0f}s "
                f"at jobs={current_jobs}) — guidance only; this run uses "
                f"jobs={current_jobs}.")
    return (f"NOTE: this machine's benchmark history measured jobs={best} "
            f"fastest ({means[best]:.0f}s mean); no measured variant at "
            f"jobs={current_jobs} — guidance only; this run uses "
            f"jobs={current_jobs}.")


def page_count_for(pdfs: list[Path], page_range: list[int] | None = None) -> int | None:
    """Best-effort total page count across PDFs (shared pdfinfo probe).

    With a page_range, counts the requested pages (the CLI validates the
    range against each document length before conversion); without one,
    counts every page. Returns None when pypdfium2 is unavailable or any
    document fails to open — partial sums would misrepresent the workload.
    Per-document probing is the shared pdfinfo.pdf_page_count owner
    (cohesion pass step 19 / A11); the availability gate below is kept so
    an empty list with no library still reports None exactly as before.
    """
    try:
        import pypdfium2  # noqa: F401 — availability gate: absent lib -> None
    except ImportError:
        # Optional rasterizer metadata lib — the row simply omits page_count.
        return None
    from .pdfinfo import pdf_page_count
    total = 0
    for p in pdfs:
        n = pdf_page_count(p)
        if n is None:
            # Any unreadable document invalidates the whole count — report None.
            return None
        if page_range:
            # Count the requested pages that exist in this document (the
            # CLI validates ranges before conversion; clamp defensively).
            total += len({q for q in page_range if 1 <= q <= n})
        else:
            total += n
    return total


def format_report(rows: list[dict[str, Any]]) -> str:
    """Render the trend report (pure formatting — no file access).

    Groups rows by machine. Run rows (scope "run" — the default for rows
    predating the key) print the latest run's identity and outcome, the
    wall-time mean/min/max, the mean seconds/page throughput over rows with
    a known page count, and — over rows that measured power (item 43) — the
    mean energy in Wh and pages/kWh. Per-file rows (roadmap 63, scope
    "file") are aggregated separately per machine — a count, the mean
    s/page over rows with a known page count, and the total recorded
    duration — and never enter the run-row statistics.
    """
    if not rows:
        return "(no rows)"
    machines: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        machines.setdefault(str(r.get("machine") or "(unknown)"), []).append(r)
    n_file = sum(1 for r in rows if r.get("scope") == "file")
    header = f"Benchmark report — {len(rows)} row(s) across {len(machines)} machine(s)"
    if n_file:
        header += f" ({len(rows) - n_file} run + {n_file} per-file)"
    lines = [header, ""]
    for machine in sorted(machines):
        machine_rows = sorted(machines[machine], key=lambda r: str(r.get("ts") or ""))
        run_rows = [r for r in machine_rows if r.get("scope", "run") != "file"]
        file_rows = [r for r in machine_rows if r.get("scope") == "file"]
        head = f"{machine}: {len(run_rows)} run(s)"
        if file_rows:
            head += f" + {len(file_rows)} per-file row(s)"
        lines.append(head)
        if run_rows:
            latest = run_rows[-1]
            lines.append(
                f"  latest: {latest.get('ts')} | backend {latest.get('backend')} | "
                f"source {latest.get('source')} | pages {latest.get('pages')} "
                f"({latest.get('page_count')}) | wall {latest.get('wall_seconds')} s | "
                f"converted {latest.get('converted')}/{latest.get('total')} "
                f"failed {latest.get('failed')}"
            )
            walls = [float(r["wall_seconds"]) for r in run_rows
                     if isinstance(r.get("wall_seconds"), (int, float))]
            # Throughput is only meaningful when the row knows its page count.
            throughput = [float(r["wall_seconds"]) / float(r["page_count"])
                          for r in run_rows
                          if isinstance(r.get("wall_seconds"), (int, float))
                          and isinstance(r.get("page_count"), (int, float))
                          and float(r["page_count"]) > 0]
            if walls:
                lines.append(
                    f"  wall: mean {sum(walls) / len(walls):.1f} s | "
                    f"min {min(walls):.1f} s | max {max(walls):.1f} s"
                )
            if throughput:
                lines.append(f"  throughput: mean {sum(throughput) / len(throughput):.1f} s/page")
            # Energy view (item 43) — only rows that actually measured power.
            energy = [float(r["power"]["energy_wh"]) for r in run_rows
                      if isinstance(r.get("power"), dict)
                      and isinstance(r["power"].get("energy_wh"), (int, float))]
            ppk = [float(r["power"]["pages_per_kwh"]) for r in run_rows
                   if isinstance(r.get("power"), dict)
                   and isinstance(r["power"].get("pages_per_kwh"), (int, float))]
            if energy:
                line = f"  energy: mean {sum(energy) / len(energy):.2f} Wh"
                if ppk:
                    line += f" | pages/kWh mean {sum(ppk) / len(ppk):.1f}"
                lines.append(line)
        if file_rows:
            # Roadmap 63 aggregate — timing only (per-file rows carry no power).
            f_through = [float(r["wall_seconds"]) / float(r["page_count"])
                         for r in file_rows
                         if isinstance(r.get("wall_seconds"), (int, float))
                         and isinstance(r.get("page_count"), (int, float))
                         and float(r["page_count"]) > 0]
            f_secs = [float(r["wall_seconds"]) for r in file_rows
                      if isinstance(r.get("wall_seconds"), (int, float))]
            line = f"  per-file: {len(file_rows)} file(s)"
            if f_through:
                line += (f" | mean {sum(f_through) / len(f_through):.1f} s/page "
                         f"({len(f_through)} with known pages)")
            if f_secs:
                line += f" | total {sum(f_secs):.0f} s ({sum(f_secs) / 3600:.2f} h)"
            lines.append(line)
        lines.append("")
    return "\n".join(lines).rstrip()