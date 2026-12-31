#!/usr/bin/env bash
# env.sh — Shared environment detection + auto-fix for pdfs-to-epub.
#
# Source this file. Functions (all output to stderr except env_ensure,
# which prints the resolved env python on stdout):
#   env_find_conda   — locate conda.sh; sets CONDA_SH, CONDA_BASE
#   env_resolve_python — sets ENV_PY (env python path, may be empty)
#   env_missing      — prints MISSING lines to stderr; returns 0 if none, else 1
#   env_auto_fix     — create env + install deps (calls pip); returns 0/1
#   env_ensure MODE  — MODE = check | no-install | fix; fix mode prints ENV_PY
#                       on stdout (check/no-install report via exit code + stderr)
#   env_nvidia_backend_fallback — export SURYA_INFERENCE_BACKEND=llamacpp when
#                       an NVIDIA GPU lacks docker/nvidia-ctk (vllm can't start)
#   env_all_env_python — set ALL_ENV_PY to envs/$CONDA_ENV/bin/python3
#                       (conda info --base + home-layout scan; empty when absent)
#
# Variables set (and used): CONDA_ENV, CONDA_SH, CONDA_BASE, ENV_PY,
# ALL_ENV_PY, REQUIRED_MODS (space-separated), REQUIRED_BINS.

CONDA_ENV="${CONDA_ENV:-pdfs-to-epub}"
REQUIRED_MODS="${REQUIRED_MODS:-yaml pypdfium2 PySide6}"
REQUIRED_BINS="${REQUIRED_BINS:-surya_ocr pandoc}"

env_find_conda() {
    CONDA_SH=""
    for candidate in \
        "$HOME/miniconda3/etc/profile.d/conda.sh" \
        "$HOME/anaconda3/etc/profile.d/conda.sh" \
        "$HOME/miniforge3/etc/profile.d/conda.sh" \
        "$HOME/mambaforge/etc/profile.d/conda.sh" \
        "$HOME/.conda/etc/profile.d/conda.sh"; do
        [[ -f "$candidate" ]] && CONDA_SH="$candidate" && break
    done
    if [[ -z "$CONDA_SH" ]] && command -v conda &>/dev/null; then
        CONDA_SH="$(conda info --base 2>/dev/null)/etc/profile.d/conda.sh"
    fi
    if [[ -f "$CONDA_SH" ]]; then
        CONDA_BASE="$(cd "$(dirname "$CONDA_SH")/../.." && pwd)"
    else
        CONDA_BASE=""
    fi
    return 0
}

# NVIDIA GPU backend fallback — shared by the CLI shim (pdfs-to-epub.sh) and
# the GUI launcher (launch-gui.sh); one owner for the stanza both ran before.
# If the backend is not pinned, surya auto-detects: NVIDIA -> vllm (docker).
# If docker is absent or the NVIDIA container toolkit is removed
# (no `nvidia-ctk`), vllm cannot start — fall back to the llamacpp backend.
env_nvidia_backend_fallback() {
    if [[ -z "${SURYA_INFERENCE_BACKEND:-}" ]]; then
        if [[ -e /dev/nvidia0 || -e /proc/driver/nvidia/version ]]; then
            if ! command -v docker >/dev/null 2>&1 || ! command -v nvidia-ctk >/dev/null 2>&1; then
                export SURYA_INFERENCE_BACKEND=llamacpp
            fi
        fi
    fi
    return 0
}

# All-backends env resolution — shared by the CLI shim and the GUI launcher.
# Prefers the all-backends conda env (the $CONDA_ENV env): scans
# `conda info --base` plus the home-layout installs for
# envs/$CONDA_ENV/bin/python3, first match wins. Sets ALL_ENV_PY (empty when
# no env found). Same scan order the two callers used before the extraction.
env_all_env_python() {
    ALL_ENV_PY=""
    local cands="" base_from_cmd prefix
    base_from_cmd="$(conda info --base 2>/dev/null || true)"
    [[ -n "$base_from_cmd" ]] && cands="$base_from_cmd"
    for prefix in "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/.conda"; do
        [[ -x "$prefix/envs/$CONDA_ENV/bin/python3" ]] && cands="$cands $prefix"
    done
    for prefix in $cands; do
        if [[ -x "$prefix/envs/$CONDA_ENV/bin/python3" ]]; then
            ALL_ENV_PY="$prefix/envs/$CONDA_ENV/bin/python3"
            break
        fi
    done
    return 0
}

env_resolve_python() {
    ENV_PY=""
    [[ -n "$CONDA_BASE" ]] && ENV_PY="$CONDA_BASE/envs/$CONDA_ENV/bin/python3"
    [[ -n "$ENV_PY" && ! -x "$ENV_PY" ]] && ENV_PY=""
    return 0
}

env_missing() {
    ENV_MISSING=0
    note_missing() { echo "MISSING: $*" >&2; ENV_MISSING=1; }

    if [[ -z "$ENV_PY" ]]; then
        note_missing "conda env '$CONDA_ENV'"
        local CHECK_PY
        CHECK_PY="$(command -v python3 || true)"
    else
        local CHECK_PY="$ENV_PY"
    fi

    if [[ -n "$CHECK_PY" ]]; then
        local mod
        for mod in $REQUIRED_MODS; do
            "$CHECK_PY" -c "import $mod" &>/dev/null || note_missing "python module '$mod'"
        done
    fi

    command -v surya_ocr &>/dev/null && OCR_FOUND=1 || OCR_FOUND=0
    if [[ -n "$ENV_PY" && -x "$ENV_PY" && ! -x "$(dirname "$ENV_PY")/surya_ocr" ]] && [[ "$OCR_FOUND" == "0" ]]; then
        note_missing "surya_ocr (OCR engine)"
    elif [[ -z "$ENV_PY" && "$OCR_FOUND" == "0" ]]; then
        note_missing "surya_ocr (OCR engine)"
    fi

    command -v pandoc &>/dev/null || note_missing "pandoc"

    return "$ENV_MISSING"
}

env_auto_fix() {
    [[ -z "$CONDA_SH" || ! -f "$CONDA_SH" ]] && {
        echo "ERROR: conda not found; cannot create env '$CONDA_ENV'." >&2
        echo "Install Miniconda/Miniforge, then: conda create -y -n $CONDA_ENV python=3.12" >&2
        return 1
    }
    # shellcheck disable=SC1090
    source "$CONDA_SH"

    env_resolve_python
    if [[ -z "$ENV_PY" ]]; then
        echo "Creating conda env '$CONDA_ENV' (python 3.12) — this can take a few minutes…" >&2
        if ! conda create -y -n "$CONDA_ENV" python=3.12; then
            echo "ERROR: failed to create env '$CONDA_ENV'." >&2
            return 1
        fi
        env_resolve_python
        if [[ -z "$ENV_PY" ]]; then
            conda activate "$CONDA_ENV" 2>/dev/null && [[ -n "${CONDA_PREFIX:-}" ]] && ENV_PY="$CONDA_PREFIX/bin/python3"
        fi
    fi

    if [[ -z "$ENV_PY" || ! -x "$ENV_PY" ]]; then
        echo "ERROR: could not locate env python for '$CONDA_ENV'." >&2
        return 1
    fi

    local need_install=0
    "$ENV_PY" -c "import yaml, pypdfium2, PySide6" &>/dev/null || need_install=1
    { [[ -x "$(dirname "$ENV_PY")/surya_ocr" ]] || command -v surya_ocr &>/dev/null; } || need_install=1

    if [[ "$need_install" == "1" ]]; then
        echo "Installing python deps into env '$CONDA_ENV'…" >&2
        if ! "$ENV_PY" -m pip install --quiet PyYAML pypdfium2 PySide6 surya-ocr; then
            echo "ERROR: pip install failed in env '$CONDA_ENV'." >&2
            return 1
        fi
    fi
    return 0
}

env_setup() {
    # Explicit one-time setup (cohesion pass step 10): create the env when
    # missing and install the Python deps when needed — the mechanics are
    # env_auto_fix's, this name marks setup.sh's call site so the repair
    # path (env_ensure) and the explicit-setup path never drift apart.
    # Callers keep their own headers and map the return code to their own
    # error contract.
    env_auto_fix
}

env_ensure() {
    local mode="${1:-fix}"
    env_find_conda
    env_resolve_python

    case "$mode" in
        check)
            env_missing
            return $?
            ;;
        no-install)
            local rc=0
            env_missing || rc=1
            if [[ "$rc" == "1" ]]; then
                echo "Run without --no-install to auto-fix, or manually:" >&2
                echo "  conda create -y -n $CONDA_ENV python=3.12" >&2
                echo "  conda activate $CONDA_ENV && pip install surya-ocr pypdfium2 PySide6 PyYAML" >&2
            fi
            return "$rc"
            ;;
        fix)
            env_auto_fix || return 1
            env_resolve_python
            if ! env_missing; then
                echo "ERROR: environment still incomplete after auto-fix." >&2
                return 1
            fi
            echo "$ENV_PY"
            return 0
            ;;
        *)
            echo "unknown mode: $mode" >&2
            return 2
            ;;
    esac
}

# GPU acceleration check (advisory). Prints a status line to stdout/stderr.
# Returns 0 if a GPU-backed lib was found (or no GPU hardware detected with a
# warning), non-zero only when a llama-server is present but its backend lib
# is missing. Never installs anything — just reports and tells the user what
# to run.
env_check_gpu() {
    local platform
    platform="$(uname -s 2>/dev/null || echo unknown)"

    local llama_bin
    llama_bin="$(command -v llama-server 2>/dev/null || true)"

    if [[ -z "$llama_bin" ]]; then
        echo "WARN: llama-server not found on PATH — surya will fail. Install llama.cpp (see docs/user/conda-env-setup.md)." >&2
        return 2
    fi

    # Search ggml backend libs in the usual install locations.
    local f
    find_lib() {
        find /usr/lib /usr/local/lib /opt/homebrew/Cellar /usr/local/Cellar /opt/homebrew/lib \
            -maxdepth 6 -name "$1" 2>/dev/null | head -1
    }

    if [[ "$platform" == "Darwin" ]]; then
        if f="$(find_lib 'libggml-metal.*')" && [[ -n "$f" ]]; then
            echo "GPU:  Metal ($f)"
            return 0
        fi
        echo "WARN: Metal backend not found (libggml-metal) — surya will run CPU-only." >&2
        echo "      brew install llama.cpp  (Homebrew build is Metal-enabled)" >&2
        return 1
    fi

    # Linux
    if command -v nvidia-smi &>/dev/null || [[ -e /proc/driver/nvidia/version ]]; then
        if f="$(find_lib 'libggml-cuda.*')" && [[ -n "$f" ]]; then
            echo "GPU:  CUDA ($f)"
            return 0
        fi
        echo "WARN: CUDA backend not found (libggml-cuda) — surya will run CPU-only." >&2
        echo "      install the distro ggml-cuda + llama-cpp (e.g. pacman -S ggml-cuda llama-cpp)" >&2
        return 1
    fi

    if [[ -e /dev/kfd ]] || command -v amd-smi &>/dev/null || [[ -e /sys/class/drm/card0 ]]; then
        if f="$(find_lib 'libggml-hip.*')" && [[ -n "$f" ]]; then
            echo "GPU:  ROCm/HIP ($f)"
            return 0
        fi
        echo "WARN: ROCm/HIP backend not found (libggml-hip) — surya will run CPU-only." >&2
        echo "      pacman -S ggml-hip llama-cpp   (fixes the missing libs AND any stale" >&2
        echo "      broken /usr/local/bin/llama-server shadowing the system one)" >&2
        return 1
    fi

    echo "WARN: no NVIDIA or AMD GPU detected — surya will run CPU-only." >&2
    return 1
}
