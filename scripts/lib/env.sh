#!/usr/bin/env bash
# env.sh — Shared environment detection + auto-fix for pdfs-to-epub.
#
# Source this file. Functions (all output to stderr except env_ensure,
# which prints the resolved env python on stdout):
#   env_find_conda   — locate conda.sh; sets CONDA_SH, CONDA_BASE
#   env_resolve_python — sets ENV_PY (env python path, may be empty)
#   env_missing      — prints MISSING lines to stderr; returns 0 if none, else 1
#   env_auto_fix     — create env + install deps (calls pip); returns 0/1
#   env_ensure MODE  — MODE = check | no-install | fix; prints ENV_PY on stdout
#
# Variables set (and used): CONDA_ENV, CONDA_SH, CONDA_BASE, ENV_PY,
# REQUIRED_MODS (space-separated), REQUIRED_BINS.

CONDA_ENV="${CONDA_ENV:-surya}"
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
