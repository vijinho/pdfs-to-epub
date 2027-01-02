"""Hermetic tests for pdfs_to_epub.server_health (roadmap 98).

The guard is stdlib-only and fully hermetic here: the sentinel cache dir,
urlopen, the GPU-vendor probe, and the clock are all monkeypatched — no
network, no filesystem outside tmp_path, no real server. The units pinned:
backend resolution (env + auto), sentinel reads, URL resolution (external
server + sentinel port), the /health probe, both token-progress formats
(mlx JSON + Prometheus) with the absent-counter None, the one-shot
pre-dispatch check (cold start, retry-once, verdict), and the in-book
monitor (failure streak + token-wedge verdicts + the B113 post-spawn
load-window tolerance).
"""

import json
import os
import time

import pytest

from pdfs_to_epub import server_health
from pdfs_to_epub.server_health import (
    HEALTH_FAILURE_STREAK,
    ServerMonitor,
    resolve_backend,
    resolve_server_url,
    sentinel_pid,
    server_health_check,
)


class _FakeResponse:
    """A urlopen response stand-in (status + read + context manager)."""

    def __init__(self, status=200, body=b""):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _clean_env(monkeypatch):
    """Clear every env var the guard reads (host-independence)."""
    for var in ("SURYA_INFERENCE_BACKEND", "SURYA_INFERENCE_URL", "SURYA_INFERENCE_HOST"):
        monkeypatch.delenv(var, raising=False)


# ── Backend resolution ───────────────────────────────────────────────────────


def test_resolve_backend_env_wins(monkeypatch):
    """SURYA_INFERENCE_BACKEND wins over the auto path (surya's own rule)."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "Mlx")
    assert resolve_backend() == "mlx"  # lowercased like surya's own handling


def test_resolve_backend_auto_nvidia(monkeypatch):
    """No env: NVIDIA → vllm (surya's auto selection, mirrored)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: "nvidia")
    assert resolve_backend() == "vllm"


def test_resolve_backend_auto_else_llamacpp(monkeypatch):
    """No env: non-NVIDIA → llamacpp."""
    _clean_env(monkeypatch)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    assert resolve_backend() == "llamacpp"


# ── Sentinel reads ───────────────────────────────────────────────────────────


def test_sentinel_round_trip(monkeypatch, tmp_path):
    """The keep-alive sentinel carries {port, pid}; sentinel_pid reads it."""
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    (tmp_path / "llamacpp_server.json").write_text(
        json.dumps({"port": 49653, "pid": 34112, "backend": "llamacpp"}))
    assert sentinel_pid("llamacpp") == 34112


def test_sentinel_missing_or_malformed(monkeypatch, tmp_path):
    """Missing file, non-dict, and corrupt JSON all read as None (never raise)."""
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    assert sentinel_pid("llamacpp") is None               # missing
    (tmp_path / "llamacpp_server.json").write_text("[not, a, dict]")
    assert sentinel_pid("llamacpp") is None               # non-dict
    (tmp_path / "mlx_server.json").write_text("{corrupt")
    assert sentinel_pid("mlx") is None                    # corrupt


# ── URL resolution ───────────────────────────────────────────────────────────


def test_resolve_server_url_external_wins(monkeypatch):
    """SURYA_INFERENCE_URL wins over the sentinel (surya skips the spawn)."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://host:9999/")
    assert resolve_server_url() == "http://host:9999"  # trailing slash stripped


def test_resolve_server_url_sentinel_port(monkeypatch, tmp_path):
    """No external URL: the sentinel's port on the default host."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "mlx")
    (tmp_path / "mlx_server.json").write_text(json.dumps({"port": 57814, "pid": 83277}))
    assert resolve_server_url() == "http://127.0.0.1:57814"


def test_resolve_server_url_host_override(monkeypatch, tmp_path):
    """SURYA_INFERENCE_HOST overrides the default 127.0.0.1."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "mlx")
    monkeypatch.setenv("SURYA_INFERENCE_HOST", "10.0.0.5")
    (tmp_path / "mlx_server.json").write_text(json.dumps({"port": 57814}))
    assert resolve_server_url() == "http://10.0.0.5:57814"


def test_resolve_server_url_cold_start(monkeypatch, tmp_path):
    """No env and no sentinel → None (cold start — the backend spawns one)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    assert resolve_server_url() is None


# ── /health probe ────────────────────────────────────────────────────────────


def test_probe_health_semantics(monkeypatch):
    """200 = healthy; non-200 and connection errors = unhealthy (never raise)."""
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200))
    assert server_health.probe_health("http://fake:1") is True
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(503))
    assert server_health.probe_health("http://fake:1") is False
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    assert server_health.probe_health("http://fake:1") is False


# ── Token progress (both server formats + absent) ───────────────────────────


def test_token_progress_mlx_json(monkeypatch):
    """mlx_vlm.server serves /metrics as JSON — summary.generated_tokens_total."""
    body = json.dumps({"summary": {"generated_tokens_total": 42}}).encode()
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200, body))
    assert server_health.token_progress("http://fake:1") == 42.0


def test_token_progress_prometheus(monkeypatch):
    """llama.cpp/vllm with --metrics: Prometheus tokens_predicted_total."""
    body = b"# HELP tokens_predicted_total ...\ntokens_predicted_total 42\n"
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200, body))
    assert server_health.token_progress("http://fake:1") == 42.0


def test_token_progress_ignores_created_and_bucket_lines(monkeypatch):
    """B102: the export's companion lines (tokens_predicted_total_created /
    _bucket) never answer for the counter — if one precedes the sample line
    the old startswith match returned its constant timestamp, and
    ServerMonitor would baseline it and call a wedge mid-generation. The
    exact metric-name match skips them and finds the sample."""
    body = (b"# HELP tokens_predicted_total ...\n"
            b"# TYPE tokens_predicted_total counter\n"
            b"tokens_predicted_total_created{model=\"x\"} 1735689600.0\n"
            b"tokens_predicted_total_bucket{model=\"x\",le=\"1.0\"} 0\n"
            b"tokens_predicted_total 42\n")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200, body))
    assert server_health.token_progress("http://fake:1") == 42.0


def test_token_progress_labelled_sample_line(monkeypatch):
    """B102 regression guard: a labelled sample line (the shape vllm emits —
    tokens_predicted_total{model=...} 42) still matches — the label set is
    stripped before the exact-name comparison."""
    body = b'tokens_predicted_total{model="x",name="y"} 42\n'
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200, body))
    assert server_health.token_progress("http://fake:1") == 42.0


def test_token_progress_absent(monkeypatch):
    """No endpoint (a llama-server started without --metrics → 501) → None —
    the health probe alone is the guard for that server."""
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    assert server_health.token_progress("http://fake:1") is None
    # An endpoint serving neither format → None too.
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200, b"no counters here"))
    assert server_health.token_progress("http://fake:1") is None


# ── One-shot pre-dispatch check ──────────────────────────────────────────────


def test_health_check_cold_start_is_healthy(monkeypatch, tmp_path):
    """No recorded server: healthy — the backend spawns one on demand."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    healthy, detail = server_health_check()
    assert healthy is True
    assert "cold start" in detail


def test_health_check_healthy_server(monkeypatch):
    """A healthy server reports healthy with its URL."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(200))
    healthy, detail = server_health_check()
    assert healthy is True
    assert "healthy" in detail and "http://fake:1" in detail


def test_health_check_unhealthy_retries_once(monkeypatch, tmp_path):
    """A dead server is probed twice (a transient blip never defers a book);
    the verdict carries the retry report + the sentinel pid state."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    pauses = []
    monkeypatch.setattr(server_health.time, "sleep", lambda s: pauses.append(s))
    healthy, detail = server_health_check()
    assert healthy is False
    assert "/health unreachable twice" in detail
    assert "pid unknown" in detail  # no sentinel — pid state reported honestly
    assert len(pauses) == 1         # exactly one retry pause


def test_health_check_transient_blip_does_not_defer(monkeypatch):
    """First probe fails, second succeeds → healthy (the retry saves the book)."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    attempts = []

    def flaky(url, timeout=None):
        attempts.append(url)
        if len(attempts) == 1:
            raise ConnectionRefusedError()
        return _FakeResponse(200)

    monkeypatch.setattr(server_health, "urlopen", flaky)
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    healthy, _detail = server_health_check()
    assert healthy is True


def test_health_check_stale_sentinel_is_cold_start(monkeypatch, tmp_path):
    """B105: a dead sentinel pid (the keep-alive server idle-exited) with no
    external URL pinned reads as a cold start — the backend spawns a fresh
    server on demand instead of deferring every book against the stale
    record (which never self-heals: the overwriting spawn only fires on a
    cold start)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    (tmp_path / "llamacpp_server.json").write_text(
        json.dumps({"port": 49653, "pid": 424242, "backend": "llamacpp"}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    monkeypatch.setattr(server_health, "_pid_alive", lambda pid: False)
    healthy, detail = server_health_check()
    assert healthy is True
    assert "stale sentinel" in detail and "cold start" in detail


def test_health_check_stale_sentinel_external_url_defers(monkeypatch, tmp_path):
    """B105: with an external server pinned there is no local spawn to fall
    back to — a dead sentinel pid still defers (the pinned server is gone
    and nothing can replace it)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    (tmp_path / "llamacpp_server.json").write_text(
        json.dumps({"port": 49653, "pid": 424242, "backend": "llamacpp"}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    monkeypatch.setattr(server_health, "_pid_alive", lambda pid: False)
    healthy, detail = server_health_check()
    assert healthy is False
    assert "/health unreachable twice" in detail


def test_health_check_live_pid_defers(monkeypatch, tmp_path):
    """B105 boundary: a live pid that is unreachable is hung/wedged, not
    exited — the defer behaviour stays (the server exists but is stuck)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    (tmp_path / "llamacpp_server.json").write_text(
        json.dumps({"port": 49653, "pid": 424242, "backend": "llamacpp"}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    monkeypatch.setattr(server_health, "_pid_alive", lambda pid: True)
    healthy, detail = server_health_check()
    assert healthy is False
    assert "hung or wedged" in detail


def test_health_check_docker_sentinel_pid_null_is_cold_start(monkeypatch, tmp_path):
    """B111: the docker runtime never records a host pid (the sentinel's
    pid is null — the container's pid lives in its own namespace), so
    B105's pid-based liveness check cannot run there. A pid-null docker
    sentinel that fails the probe twice reads as a cold start — the
    container exited between runs and the next dispatch spawns a fresh one
    instead of deferring every book against the stale record."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "vllm")
    (tmp_path / "vllm_server.json").write_text(
        json.dumps({"port": 48839, "pid": None, "runtime": "docker",
                    "cleanup_id": "surya-vllm-48839"}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    healthy, detail = server_health_check()
    assert healthy is True
    assert "cold start" in detail and "docker" in detail


def test_health_check_pid_null_non_docker_defers(monkeypatch, tmp_path):
    """B111 boundary: a pid-null sentinel on a non-docker runtime keeps the
    defer behaviour — the docker escape is scoped to the runtime that never
    records a host pid; any other no-pid record stays conservative."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    (tmp_path / "llamacpp_server.json").write_text(
        json.dumps({"port": 49653, "pid": None}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(server_health.time, "sleep", lambda s: None)
    healthy, detail = server_health_check()
    assert healthy is False
    assert "/health unreachable twice" in detail


# ── In-book monitor ──────────────────────────────────────────────────────────


def test_monitor_failure_streak(monkeypatch, tmp_path):
    """The verdict needs a consecutive /health failure streak; a healthy
    probe resets it (transient blips never condemn the server)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    for _ in range(HEALTH_FAILURE_STREAK - 1):
        assert monitor.check() is None
    verdict = monitor.check()
    assert verdict is not None and "server unhealthy" in verdict

    # Streak reset: F F T F F → still no verdict; the third consecutive one is.
    results = [False, False, True, False, False]

    def flaky(url, timeout=None):
        ok = results.pop(0) if len(results) > 1 else results[0]
        if ok:
            return _FakeResponse(200)
        raise ConnectionRefusedError()

    monkeypatch.setattr(server_health, "urlopen", flaky)
    monitor2 = ServerMonitor()
    assert monitor2.check() is None
    assert monitor2.check() is None
    assert monitor2.check() is None   # healthy — streak reset
    assert monitor2.check() is None   # F (streak 1)
    assert monitor2.check() is None   # F (streak 2)
    assert monitor2.check() is not None  # F (streak 3) → verdict


def test_monitor_no_server_is_healthy(monkeypatch, tmp_path):
    """No recorded server mid-book: None — the backend may spawn one."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    assert ServerMonitor().check() is None


def test_monitor_load_window_tolerates_fresh_sentinel(monkeypatch, tmp_path):
    """B113: a server spawned within the load window (/health down while the
    model loads) never condemns — health failures against a young sentinel
    are tolerated for more than a full failure streak."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    # The sentinel was just written (spawn time = now) — young by construction.
    (tmp_path / "llamacpp_server.json").write_text(json.dumps({"port": 41203}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    # More ticks than HEALTH_FAILURE_STREAK — still no verdict: the load
    # window tolerates every failure while the sentinel is young.
    for _ in range(HEALTH_FAILURE_STREAK + 2):
        assert monitor.check() is None


def test_monitor_load_window_expires_then_verdicts(monkeypatch, tmp_path):
    """B113: once the sentinel ages past the load window, the normal streak
    rule applies again — a genuinely dead server is still condemned."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    path = tmp_path / "llamacpp_server.json"
    path.write_text(json.dumps({"port": 41203}))
    aged = time.time() - server_health.LOAD_WINDOW_SECONDS - 5
    os.utime(path, (aged, aged))   # spawned beyond the load window
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    for _ in range(HEALTH_FAILURE_STREAK - 1):
        assert monitor.check() is None
    verdict = monitor.check()
    assert verdict is not None and "server unhealthy" in verdict


def test_monitor_load_window_external_url_not_tolerated(monkeypatch, tmp_path):
    """B113 boundary: a pinned external URL has no local spawn to load —
    even with a young sentinel, the strict streak rule condemns."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    (tmp_path / "llamacpp_server.json").write_text(json.dumps({"port": 41203}))
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    for _ in range(HEALTH_FAILURE_STREAK - 1):
        assert monitor.check() is None
    verdict = monitor.check()
    assert verdict is not None and "server unhealthy" in verdict


def test_load_window_override_default_and_clamp(monkeypatch):
    """Roadmap 152: the effective window is the default when unset;
    set_load_window coerces at the seam — a negative clamps to 0 (no
    tolerance, the pre-B113 strict behaviour)."""
    monkeypatch.setattr(server_health, "_load_window_override", None)
    assert server_health.load_window_seconds() == server_health.LOAD_WINDOW_SECONDS
    server_health.set_load_window(600)
    assert server_health.load_window_seconds() == 600.0
    server_health.set_load_window(-5)
    assert server_health.load_window_seconds() == 0.0


def test_monitor_load_window_zero_disables_tolerance(monkeypatch, tmp_path):
    """Roadmap 152: a 0 window disables the B113 tolerance — even a fresh
    sentinel condemns after the failure streak (the pre-B113 strict
    behaviour the key makes reachable without a code change)."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    monkeypatch.setattr(server_health, "_load_window_override", 0.0)
    (tmp_path / "llamacpp_server.json").write_text(json.dumps({"port": 41203}))
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    for _ in range(HEALTH_FAILURE_STREAK - 1):
        assert monitor.check() is None
    verdict = monitor.check()
    assert verdict is not None and "server unhealthy" in verdict


def test_monitor_load_window_override_widens(monkeypatch, tmp_path):
    """Roadmap 152: a raised window tolerates a slow load past the default —
    a 400 s-old sentinel (past the 300 s default, within a 600 s override)
    is still tolerated for the whole widened window."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(server_health, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor", lambda: None)
    monkeypatch.setattr(server_health, "_load_window_override", 600.0)
    path = tmp_path / "llamacpp_server.json"
    path.write_text(json.dumps({"port": 41203}))
    aged = time.time() - 400
    os.utime(path, (aged, aged))   # spawned beyond the default window
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError()))
    monitor = ServerMonitor()
    for _ in range(HEALTH_FAILURE_STREAK + 2):
        assert monitor.check() is None


def test_monitor_token_wedge(monkeypatch):
    """A token counter frozen across the wedge window is the fleet wedge
    rule's zero token progress → verdict; a progressing counter never is."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(
                            200, json.dumps({"summary": {"generated_tokens_total": 42}}).encode()))
    clock = iter([0.0, server_health.TOKEN_WEDGE_SECONDS + 1])
    monkeypatch.setattr(server_health.time, "monotonic", lambda: next(clock))
    monitor = ServerMonitor()
    assert monitor.check() is None  # baseline set
    verdict = monitor.check()       # frozen past the wedge window
    assert verdict is not None and "frozen" in verdict

    # Progressing counter: the baseline moves — never a verdict.
    clock2 = iter([0.0, server_health.TOKEN_WEDGE_SECONDS + 1])
    monkeypatch.setattr(server_health.time, "monotonic", lambda: next(clock2))
    counter = iter([42.0, 43.0])
    monkeypatch.setattr(server_health, "urlopen",
                        lambda url, timeout=None: _FakeResponse(
                            200, json.dumps({"summary": {"generated_tokens_total": next(counter)}}).encode()))
    monitor2 = ServerMonitor()
    assert monitor2.check() is None  # baseline 42
    assert monitor2.check() is None  # 43 ≠ 42 — progressing


def test_monitor_no_token_counter_is_probe_only(monkeypatch):
    """A server without a token counter (llama-server without --metrics) is
    guarded by the health probe alone — a healthy probe is None."""
    _clean_env(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_URL", "http://fake:1")

    def fake(url, timeout=None):
        """Healthy /health; /metrics without a counter (501, as on a llama-server started without --metrics)."""
        if url.endswith("/health"):
            return _FakeResponse(200)
        return _FakeResponse(501, b'{"error": {"code": 501}}')

    monkeypatch.setattr(server_health, "urlopen", fake)
    assert ServerMonitor().check() is None


def test_server_unhealthy_carries_report():
    """ServerUnhealthy carries the verdict string for every front end."""
    err = server_health.ServerUnhealthy("server unhealthy: /health unreachable")
    assert isinstance(err, Exception)
    assert "server unhealthy" in str(err)


if __name__ == "__main__":
    pytest.main([__file__])