"""Surya inference-server health guard (roadmap 98).

Purpose: the surya inference server (user-managed, never blind-killed per the
fleet rules — docs/user/large-library-guide.md §7) can hang or die mid-run; the CLI
surfaces per-book failures ("OCR failed") but does not guard the server
itself. This module probes the server once per OCR attempt that has a
dispatch — before the chunk dispatch loop, skipped for a fully-checkpointed
book that needs zero OCR (B100) — and periodically during a book, so a
dead/hung server defers the book with a clear report instead of burning
wall time or spamming opaque failures. The
guard never kills the server — the restart follows the huge-book rule (the
fleet watch decides, roadmap 94), not automation (the recorded decision (a):
probe + defer, not auto-restart).

Server discovery mirrors surya's own lifecycle (surya/inference/backends/
spawn.py): an external server (SURYA_INFERENCE_URL) wins; otherwise the
keep-alive sentinel ``~/.cache/datalab/surya/<backend>_server.json`` carries
``{port, pid}`` (written by the spawning run, accurate while the server
lives). The backend mirrors surya's selection: SURYA_INFERENCE_BACKEND env,
else auto (vllm on NVIDIA, else llamacpp — surya settings.py).

Health signals (stdlib only — no new dependency):
- ``/health`` — every surya backend serves it (200 = alive; surya's own
  probe semantics);
- token progress — mlx_vlm.server serves ``/metrics`` as JSON with
  ``summary.generated_tokens_total`` (a monotonic counter); llama.cpp/vllm
  servers expose Prometheus ``tokens_predicted_total`` when started with
  ``--metrics`` (a server started without it does not — the counter is
  unavailable there and the health probe is the guard). A counter frozen
  across the wedge window is the fleet wedge rule's "zero token progress"
  (docs/user/large-library-guide.md §7).
- load-window tolerance (B113) — a cold start spawns the server on the
  first dispatch and ``/health`` stays down for the length of the model
  load; the in-book monitor tolerates health failures while the sentinel
  (written at spawn time) is younger than ``LOAD_WINDOW_SECONDS``, so a
  slow load never condemns the server.

Inputs: per-call env reads (SURYA_INFERENCE_BACKEND, SURYA_INFERENCE_URL,
SURYA_INFERENCE_HOST) + the sentinel file. Outputs: ``(healthy, detail)``
tuples from ``server_health_check()``, verdict strings from
``ServerMonitor.check()``, and ``ServerUnhealthy`` (carrying the report) —
the worker turns a verdict into the deferred-book record.
"""

from __future__ import annotations

import json  # sentinel files + the mlx /metrics JSON
import logging  # module-level logger for diagnostics
import os  # env reads + pid liveness (os.kill)
import time  # wedge-window math + the pre-dispatch retry pause
from pathlib import Path  # sentinel path handling
from typing import Any
from urllib.request import urlopen  # stdlib HTTP — no new dependency

logger = logging.getLogger(__name__)

# Probe timeouts/pauses (seconds). The pre-dispatch probe retries once after
# a short pause so a transient blip never defers a book; the in-book monitor
# needs a consecutive-failure streak before it condemns the server.
PROBE_TIMEOUT_SECONDS = 5.0
PROBE_RETRY_PAUSE_SECONDS = 2.0
# In-book monitor period + verdict thresholds.
HEALTH_CHECK_INTERVAL_SECONDS = 60.0
HEALTH_FAILURE_STREAK = 3          # 3 consecutive /health failures ≈ 3 min
TOKEN_WEDGE_SECONDS = 600.0        # 10 min without token progress = wedged
# B113: the post-spawn model-load window. A cold start spawns the server on
# the first dispatch (the sentinel is rewritten at spawn time), but /health
# stays down for the length of the model load (minutes on the docker
# runtime) — the in-book monitor tolerates health failures while the
# sentinel is younger than this window, so a slow load never condemns the
# server; a genuinely dead server's sentinel ages out and the normal streak
# rule applies (condemnation delayed by at most the window).
LOAD_WINDOW_SECONDS = 300.0

# Roadmap 152: the load window is user-varying (per-machine model-load
# times — the fleet-measured docker window is ~2-5 min), so it comes from
# the health_load_window_seconds settings key. The override is applied at
# run-context resolution (resolve_context — both frontends pass through
# it); unset → LOAD_WINDOW_SECONDS above. Module-level on purpose: the
# window is a run-wide constant set once at run start (the same class as
# the liveness tracker / progress-hook globals — no per-call threading).
_load_window_override: float | None = None


def set_load_window(seconds: float) -> None:
    """Set the effective post-spawn load window (roadmap 152).

    Values below 0 clamp to 0 — no tolerance at all (the pre-B113 strict
    behaviour: every health failure counts toward the streak). The settings
    layer already validates; this is the defensive coercion at the seam.
    """
    global _load_window_override
    _load_window_override = max(0.0, float(seconds))


def load_window_seconds() -> float:
    """The effective load window: the override when set, else the default."""
    return _load_window_override if _load_window_override is not None else LOAD_WINDOW_SECONDS


class ServerUnhealthy(Exception):
    """The inference server is dead, hung, or wedged — defer the book.

    Carries the clear report (the verdict string) so every front end can
    surface it verbatim; the book is deferred, never failed (roadmap 98).
    """


def _cache_dir() -> Path:
    """surya's sentinel cache dir (~/.cache/datalab/surya) — read-only use."""
    return Path(os.path.expanduser("~/.cache/datalab/surya"))


def resolve_backend() -> str:
    """Resolve the inference backend name the same way surya does.

    ``SURYA_INFERENCE_BACKEND`` env when set; otherwise surya's auto
    selection (vllm on NVIDIA, else llamacpp — surya settings.py), mirrored
    through the repo's own GPU-vendor detection without importing surya.
    """
    env = os.environ.get("SURYA_INFERENCE_BACKEND", "").strip().lower()
    if env:
        return env
    from .hardware import detect_gpu_vendor  # lazy: keeps the import light
    return "vllm" if detect_gpu_vendor() == "nvidia" else "llamacpp"


def read_sentinel(backend: str) -> dict[str, Any] | None:
    """Read one backend's keep-alive sentinel; None when missing/malformed."""
    path = _cache_dir() / f"{backend}_server.json"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def sentinel_pid(backend: str) -> int | None:
    """The sentinel's recorded server pid, or None when unknown."""
    data = read_sentinel(backend)
    if not data:
        return None
    pid = data.get("pid")
    return pid if isinstance(pid, int) else None


def _sentinel_age_seconds(backend: str) -> float | None:
    """Seconds since the backend's sentinel was last written, or None (B113).

    The sentinel is (re)written at spawn time, so its age bounds when the
    server spawned — the in-book load-window tolerance keys off it
    (deterministic and runtime-agnostic: no GPU-memory heuristic, no
    docker-specific probe). None when the file is missing or unreadable.
    """
    path = _cache_dir() / f"{backend}_server.json"
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None


def resolve_server_url() -> str | None:
    """The server base URL surya will use, or None when no server is recorded.

    ``SURYA_INFERENCE_URL`` (external server — surya skips the spawn) wins;
    otherwise the keep-alive sentinel's port on SURYA_INFERENCE_HOST (the
    surya default 127.0.0.1 when unset). None means cold start — the backend
    spawns a server on demand, which is healthy, not a violation.
    """
    external = os.environ.get("SURYA_INFERENCE_URL", "").strip()
    if external:
        return external.rstrip("/")
    data = read_sentinel(resolve_backend())
    if not data:
        return None
    port = data.get("port")
    if not isinstance(port, int):
        return None
    host = os.environ.get("SURYA_INFERENCE_HOST", "").strip() or "127.0.0.1"
    return f"http://{host}:{port}"


def probe_health(base_url: str, timeout: float = PROBE_TIMEOUT_SECONDS) -> bool:
    """True when the server reports healthy at /health (surya's own probe)."""
    try:
        with urlopen(f"{base_url.rstrip('/')}/health", timeout=timeout) as resp:
            # urlopen is untyped (Any) in typeshed — pin the HTTP status so the
            # comparison stays a bool instead of leaking Any into the caller.
            status: int = resp.status
            return status == 200
    except Exception:
        return False


def token_progress(base_url: str, timeout: float = PROBE_TIMEOUT_SECONDS) -> float | None:
    """The server's generated-token counter, or None when unavailable.

    mlx_vlm.server serves /metrics as JSON (``summary.generated_tokens_total``);
    llama.cpp/vllm servers expose Prometheus ``tokens_predicted_total`` when
    started with --metrics. Either counter is monotonic — a frozen value
    across the wedge window is zero token progress (the fleet wedge rule).
    None (missing endpoint, e.g. a llama-server without --metrics) means the
    health probe is the guard for that server.
    """
    try:
        with urlopen(f"{base_url.rstrip('/')}/metrics", timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except Exception:
        return None
    # JSON form (mlx_vlm.server): summary.generated_tokens_total.
    try:
        data = json.loads(body)
        summary = data.get("summary") or {}
        total = summary.get("generated_tokens_total")
        if isinstance(total, (int, float)):
            return float(total)
        return None
    except ValueError:
        pass  # not JSON — fall through to the Prometheus form
    # Prometheus form (llama.cpp / vllm with --metrics).
    for line in body.splitlines():
        parts = line.split()
        # B102: exact metric-name match (the label set is stripped, so a
        # labelled sample line still matches). startswith also matched the
        # export's own companion lines — tokens_predicted_total_created /
        # _bucket — whose trailing token is a constant timestamp; if one
        # preceded the sample line, ServerMonitor.check would baseline the
        # timestamp instead of the counter and call a wedge while the server
        # was generating tokens. Comment lines (# HELP / # TYPE) never match
        # (their first token is "#").
        name = parts[0].split("{", 1)[0] if parts else ""
        if name == "tokens_predicted_total" and len(parts) >= 2:
            try:
                return float(parts[-1])
            except ValueError:
                return None
    return None


def _pid_alive(pid: int) -> bool:
    """Signal-0 liveness probe (PermissionError = alive, owned by another user)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _pid_state(pid: int | None) -> str:
    """The sentinel pid's liveness as a report fragment."""
    if pid is None:
        return "pid unknown"
    return f"sentinel pid {pid} {'alive — hung or wedged' if _pid_alive(pid) else 'dead'}"


def server_health_check() -> tuple[bool, str]:
    """One-shot pre-dispatch probe: (healthy, detail) for the report.

    Retries once after a short pause so a transient blip never defers a
    book. No recorded server (cold start) is healthy — the backend spawns
    one on demand and the first book absorbs the model-load cost.

    A dead-pid sentinel reads as a cold start too (B105) — the exited
    server's record must not defer the next run. A pid-null docker sentinel
    (the runtime never records a host pid) reads as a cold start as well
    (B111) — the pid-based liveness check cannot run there.
    """
    external = bool(os.environ.get("SURYA_INFERENCE_URL", "").strip())
    url = resolve_server_url()
    if url is None:
        return True, "no keep-alive server recorded — cold start (the backend spawns one on demand)"
    for attempt in (1, 2):
        if probe_health(url):
            return True, f"healthy ({url})"
        if attempt == 1:
            time.sleep(PROBE_RETRY_PAUSE_SECONDS)
    backend = resolve_backend()
    pid = sentinel_pid(backend)
    # B111: the docker runtime never records a host pid (the sentinel's pid
    # is null — the container's pid lives in its own namespace), so B105's
    # pid-based liveness check cannot run there. A pid-null docker sentinel
    # that fails the probe twice is a cold start too: the container exited
    # between runs, and the next dispatch's spawn overwrites the stale
    # record. Scoped to the docker runtime — a pid-null record on any other
    # runtime keeps the defer (conservative boundary), as does a pinned
    # external URL (no local spawn to fall back to).
    runtime = str((read_sentinel(backend) or {}).get("runtime") or "").lower()
    detail = f"/health unreachable twice at {url} ({_pid_state(pid)})"
    logger.warning("Server health check failed: %s", detail)
    if not external and pid is None and runtime == "docker":
        return True, ("stale docker sentinel (no host pid recorded) — cold start "
                      "(the backend spawns one on demand)")
    # B105: a dead sentinel pid means the recorded keep-alive server has
    # exited (e.g. idle shutdown) — it is not hung. With no external server
    # pinned, the next dispatch cold-starts and surya spawns a fresh one,
    # so report a cold start instead of deferring every book against the
    # stale record (the stale sentinel never self-heals: the spawn that
    # would overwrite it only happens on a cold start). A live pid (hung
    # or wedged) or a pinned external URL keeps the defer behaviour.
    if not external and pid is not None and not _pid_alive(pid):
        return True, (f"stale sentinel ({_pid_state(pid)}) — cold start "
                      "(the backend spawns one on demand)")
    return False, detail


class ServerMonitor:
    """Stateful periodic health check for an in-flight OCR attempt.

    ``check()`` returns a verdict string when the server is unhealthy —
    a /health failure streak (dead/hung) or a token counter frozen across
    the wedge window (the fleet wedge rule's zero token progress) — and
    None when healthy. Health failures within the post-spawn load window
    (B113 — the sentinel younger than the effective load window, i.e. the
    server may still be loading its model; the window is user-configurable
    via the health_load_window_seconds settings key — roadmap 152, default
    LOAD_WINDOW_SECONDS) are tolerated and reset the streak; an external
    URL is never tolerated (no local spawn). Call it on a fixed interval
    from the subprocess wait loop (HEALTH_CHECK_INTERVAL_SECONDS); the
    worker turns a verdict into a ``ServerUnhealthy`` and defers the book.
    A server with no token counter (e.g. a llama-server without --metrics)
    is guarded by the health probe alone.
    """

    def __init__(self) -> None:
        self._fail_streak = 0
        self._token_baseline: float | None = None
        self._token_changed_at: float | None = None

    def check(self) -> str | None:
        """One monitor tick: the verdict string, or None when healthy."""
        external = bool(os.environ.get("SURYA_INFERENCE_URL", "").strip())
        url = resolve_server_url()
        if url is None:
            return None  # no server yet — the backend may spawn one mid-book
        if not probe_health(url):
            # B113: a server spawned within the load window may still be
            # loading its model — /health is down until the load finishes.
            # Tolerate health failures while the sentinel (written at spawn
            # time) is young: the cold-start load window becomes a tolerated
            # gap instead of a mid-load condemnation. The streak resets — a
            # fresh spawn is a fresh server. Gated on the sentinel-derived
            # URL: an external server has no local spawn to load.
            if not external:
                age = _sentinel_age_seconds(resolve_backend())
                if age is not None and age < load_window_seconds():
                    self._fail_streak = 0
                    logger.debug("Server monitor: health failure tolerated — "
                                 "sentinel %.0f s old (within the load window)", age)
                    return None
            self._fail_streak += 1
            if self._fail_streak >= HEALTH_FAILURE_STREAK:
                verdict = (f"server unhealthy: /health unreachable "
                           f"{self._fail_streak} times ({_pid_state(sentinel_pid(resolve_backend()))})")
                logger.warning("Server monitor: %s", verdict)
                return verdict
            return None  # transient blip — the streak must persist
        self._fail_streak = 0
        token = token_progress(url)
        if token is None:
            return None  # no token counter — the health probe is the guard
        now = time.monotonic()
        if self._token_baseline is None or token != self._token_baseline:
            self._token_baseline = token
            self._token_changed_at = now
            return None
        # `is not None`, not truthiness — a 0.0 reading is a real timestamp.
        changed_at = self._token_changed_at
        frozen = now - changed_at if changed_at is not None else 0.0
        if frozen >= TOKEN_WEDGE_SECONDS:
            verdict = (f"server token progress frozen for {frozen / 60:.0f} min "
                       f"(wedged — zero token progress at {url})")
            logger.warning("Server monitor: %s", verdict)
            return verdict
        return None