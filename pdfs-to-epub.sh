#!/usr/bin/env bash
# pdfs-to-epub.sh — Convert PDFs to Markdown + EPUB books.
#
# Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
#
# Usage:
#   ./pdfs-to-epub.sh [options] <source_dir> [output_dir]
#
# Options:
#   --window <name>          Processing window: "off" (no pause, default),
#                           "default" (00:00–06:59), or "economy7" (00:00–07:59,
#                           midnight–8am). Deactivated windows pause conversion
#                           outside the window.
#   --parallel <n>           SURYA_INFERENCE_PARALLEL (default: 4)
#   --dpi <n>                SURYA_OCR/LAYOUT/DETECTOR DPI (default: 96)
#   --detector-batch-size <n>  DETECTOR_BATCH_SIZE (default: 64)
#   --output <dir>           Output directory for Markdown files.
#                           Default: a subfolder "output" within the source folder.
#   --dry-run                Print what would be done without doing it.
#   --verbose                Print extra debug output (env vars, per-PDF actions).
#   --version                Print the version and exit.
#   --help                   Show this help
#
# By default (no output folder specified), Markdown files are generated in a
# subfolder "output" within the source folder, and the EPUB is generated in the
# same folder as the source PDF.
#
# Example:
#   ./pdfs-to-epub.sh --window economy7 /path/to/pdfs ./output
#   ./pdfs-to-epub.sh /path/to/pdfs          # defaults: ./output subfolder, EPUB next to PDF
#
# This script orchestrates a multi-stage conversion pipeline:
#
#   Step 1: Conda activation      — activate the "markerpdf" conda env if not active
#   Step 2: Hardware detection    — detect CPU/RAM/GPU and set sensible defaults
#   Step 3: Requirements check    — verify required tools are installed (yes/no)
#   Step 4: OCR                   — PDF → Markdown via marker_single (Surya)
#   Step 5: Metadata injection    — extract PDF metadata → YAML front matter
#   Step 6: EPUB generation       — Markdown → EPUB3 via Pandoc (background)
#   Step 7: Summary               — print conversion stats
#
# The script processes PDFs in sorted order, one at a time (serial),
# to keep GPU memory usage predictable. It uses "marker_single" for
# OCR, which can optionally use GPU acceleration via Surya.
#
# A configurable "processing window" lets you pause conversion during
# the night so your PC doesn't run all day long. By default the window is
# off (no pause) — conversion begins immediately.
#
# Prerequisites:
#   - marker_single installed (with Surya OCR/GPU support)
#   - Pandoc installed (with epub3 and HTML5 image support)
#   - Optional: OLLAMA with moondream model for vision_scan.py
#   - Optional: PyPDFium2 for metadata extraction
#   - Optional: epubcheck for EPUB validation
#
# Example:
#   ./pdfs-to-epub.sh /path/to/pdfs  ./output

# Exit on error, on unset variable, and on pipe failure (strict mode)
set -euo pipefail

# Absolute path of the script's own directory (used to locate helper scripts)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ─── Version ─────────────────────────────────────────────────────────────────
# Print the version and exit immediately (before conda activation etc.)
VERSION="v1.0.0"
if command -v git &>/dev/null; then
    _git_version=$(git -C "$SCRIPT_DIR" describe --tags --always 2>/dev/null) || true
    [[ -n "${_git_version:-}" ]] && VERSION="$_git_version"
fi
for _arg in "$@"; do
    if [[ "$_arg" == "--version" || "$_arg" == "-V" ]]; then
        echo "pdfs-to-epub.sh $VERSION"
        exit 0
    fi
done

# ─── Step 1: Conda environment ───────────────────────────────────────────────
# If we're not already inside the markerpdf conda env, try to activate it.
# This keeps the script runnable from any shell, not just an activated one.
CONDA_ENV="markerpdf"
if [[ "${CONDA_DEFAULT_ENV:-}" != "$CONDA_ENV" ]] && ! command -v marker_single &>/dev/null; then
    echo "Not in conda env '$CONDA_ENV' — attempting to activate…"

    # Locate conda (miniconda/anaconda installs)
    CONDA_SH=""
    for candidate in         "$HOME/miniconda3/etc/profile.d/conda.sh"         "$HOME/anaconda3/etc/profile.d/conda.sh"         "$HOME/miniforge3/etc/profile.d/conda.sh"         "$HOME/mambaforge/etc/profile.d/conda.sh"         "$HOME/.conda/etc/profile.d/conda.sh"; do
        if [[ -f "$candidate" ]]; then
            CONDA_SH="$candidate"
            break
        fi
    done

    # Fallback: derive the conda.sh path from an existing conda installation
    if [[ -z "$CONDA_SH" ]] && command -v conda &>/dev/null; then
        CONDA_SH="$(conda info --base 2>/dev/null)/etc/profile.d/conda.sh"
    fi

    if [[ -n "$CONDA_SH" && -f "$CONDA_SH" ]]; then
        # shellcheck disable=SC1090
        source "$CONDA_SH"
        if conda activate "$CONDA_ENV"; then
            echo "Activated conda env '$CONDA_ENV'."
        else
            echo "WARNING: could not activate conda env '$CONDA_ENV' — continuing anyway." >&2
        fi
    else
        echo "WARNING: conda not found — continuing anyway." >&2
    fi

    # Final sanity check: if marker_single is still missing, warn the user
    if ! command -v marker_single &>/dev/null; then
        echo "WARNING: marker_single not found in PATH — OCR will likely fail." >&2
        echo "         Activate the env manually: conda activate $CONDA_ENV" >&2
    fi
fi

# ─── Help page ────────────────────────────────────────────────────────────────
# Prints the usage text, the environment variables the script relies on (with
# defaults and existing values), debug info, and the requirements check.
print_help() {
    # Compute auto-detected defaults so the help can show them
    local cores vram_mb auto_par auto_batch
    cores=$(nproc 2>/dev/null || echo 1)
    vram_mb=$(detect_vram_mb)
    auto_par=$(auto_parallel)
    auto_batch=$(auto_batch_size)

    cat <<HELP
Usage: ./pdfs-to-epub.sh [options] <source_dir> [output_dir]

Arguments:
  <source_dir>              Folder containing the PDFs (or a single PDF file).
                            (required)
  [output_dir]              Folder for Markdown files.
                            Default: a subfolder "output" within the source folder.

  --window <name>           Processing window: "off" (no pause),
                           "default" (00:00-06:59), or "economy7" (00:00-07:59,
                           midnight-8am). Default: off
  --parallel <n>            SURYA_INFERENCE_PARALLEL — parallel inference workers.
                           Default: auto-detected ($auto_par on this machine)
  --dpi <n>                 SURYA_OCR/LAYOUT/DETECTOR DPI.
                           Default: 96
  --detector-batch-size <n> DETECTOR_BATCH_SIZE — pages per detection batch.
                           Default: auto-detected ($auto_batch on this machine)
  --output <dir>            Output directory for Markdown files.
                           Default: a subfolder "output" within the source folder.
  --dry-run                Print what would be done without doing it.
  --verbose                Print extra debug output (env vars, per-PDF actions).
  --version                Print the version and exit.
  --help                   Show this help (including debug info)

By default (no output folder specified), Markdown files are generated in a
subfolder "output" within the source folder, and the EPUB is generated in the
same folder as the source PDF.

Example:
  ./pdfs-to-epub.sh --window economy7 /path/to/pdfs ./output
  ./pdfs-to-epub.sh /path/to/pdfs
HELP

    echo ""
    echo "Environment variables:"
    echo "  SURYA_INFERENCE_PARALLEL   default: auto-detected ($auto_par)   existing: ${SURYA_INFERENCE_PARALLEL:-<unset>}"
    echo "  DETECTOR_BATCH_SIZE        default: auto-detected ($auto_batch)   existing: ${DETECTOR_BATCH_SIZE:-<unset>}"
    echo "  SURYA_OCR_DPI              default: 96   existing: ${SURYA_OCR_DPI:-<unset>}"
    echo "  SURYA_LAYOUT_DPI           default: 96   existing: ${SURYA_LAYOUT_DPI:-<unset>}"
    echo "  SURYA_DETECTOR_DPI         default: 96   existing: ${SURYA_DETECTOR_DPI:-<unset>}"
    echo "  SURYA_INFERENCE_KEEP_ALIVE default: true   existing: ${SURYA_INFERENCE_KEEP_ALIVE:-<unset>}"
    echo "  OMP_NUM_THREADS            default: all cores ($cores)   existing: ${OMP_NUM_THREADS:-<unset>}"
    echo "  MKL_NUM_THREADS            default: all cores ($cores)   existing: ${MKL_NUM_THREADS:-<unset>}"
    echo "  OPENBLAS_NUM_THREADS       default: all cores ($cores)   existing: ${OPENBLAS_NUM_THREADS:-<unset>}"
    echo "  CONDA_DEFAULT_ENV          (read-only)   existing: ${CONDA_DEFAULT_ENV:-<unset>}"

    echo ""
    print_debug_info
    echo ""
    check_requirements
}

# ─── Debug info ────────────────────────────────────────────────────────────────
# Prints hardware/software debug information for the current environment:
# CPU, RAM, GPU, ROCm/CUDA support, conda, and tool availability.
print_debug_info() {
    local cores cpu_model ram_mb vram_mb gpu_name gpu_vendor

    # CPU: core count and model name
    cores=$(nproc 2>/dev/null || echo 1)
    cpu_model=$(awk -F: '/^model name/ {print $2; exit}' /proc/cpuinfo 2>/dev/null | sed 's/^ *//')
    [[ -z "$cpu_model" ]] && cpu_model="unknown"

    # RAM: total memory in MB
    ram_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)

    # GPU: detect vendor (NVIDIA / AMD) and VRAM via the appropriate tool
    vram_mb=0
    gpu_name=""
    gpu_vendor="none"

    if command -v nvidia-smi &>/dev/null; then
        gpu_vendor="nvidia"
        gpu_name=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)
        vram_mb=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
    elif command -v rocm-smi &>/dev/null; then
        gpu_vendor="amd"
        gpu_name=$(rocm-smi --showproductname 2>/dev/null | grep 'Card Series' | sed 's/.*Card Series: *//' | tr -d '\t' | head -1)
        local vram_bytes
        vram_bytes=$(rocm-smi --showmeminfo VRAM 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+')
        [[ -n "$vram_bytes" ]] && vram_mb=$(( vram_bytes / 1048576 ))
    elif command -v amdsmi &>/dev/null; then
        gpu_vendor="amd"
        gpu_name="AMD GPU"
        vram_mb=$(amdsmi --showmeminfo 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+' | awk '{print int($1/1048576)}')
    fi

    local rocm_ok="no" cuda_ok="no"
    if command -v rocm-smi &>/dev/null || command -v rocminfo &>/dev/null || command -v amdsmi &>/dev/null || [[ -d /opt/rocm ]]; then
        rocm_ok="yes"
    fi
    if command -v nvidia-smi &>/dev/null || command -v nvcc &>/dev/null || [[ -d /usr/local/cuda ]]; then
        cuda_ok="yes"
    fi

    local marker_ok="no" pandoc_ok="no" epubcheck_ok="no" pypdfium_ok="no" torch_ok="no"
    command -v marker_single &>/dev/null && marker_ok="yes"
    command -v pandoc &>/dev/null && pandoc_ok="yes"
    command -v epubcheck &>/dev/null && epubcheck_ok="yes"
    python3 -c "import pypdfium2" &>/dev/null && pypdfium_ok="yes"
    python3 -c "import torch" &>/dev/null && torch_ok="yes"

    local conda_env="${CONDA_DEFAULT_ENV:-none}"
    local conda_bin="not found"
    command -v conda &>/dev/null && conda_bin="$(command -v conda)"

    echo "Debug info:"
    echo "  CPU:          $cores cores ($cpu_model)"
    echo "  RAM:          ${ram_mb} MB"
    if [[ -n "$gpu_name" ]]; then
        echo "  GPU:          $gpu_name (${vram_mb} MB VRAM)"
    else
        echo "  GPU:          none detected"
    fi
    echo "  ROCm:         $rocm_ok"
    echo "  CUDA:         $cuda_ok"
    echo "  Conda env:    $conda_env"
    echo "  Conda:        $conda_bin"
    echo "  marker_single: $marker_ok"
    echo "  pandoc:       $pandoc_ok"
    echo "  epubcheck:    $epubcheck_ok"
    echo "  pypdfium2:    $pypdfium_ok"
    echo "  torch:        $torch_ok"
}

# ─── Requirements check ────────────────────────────────────────────────────────
# Checks that the command-line software the script relies on is installed.
# Prints a yes/no answer per dependency, with required/optional status.
check_requirements() {
    local marker_ok pandoc_ok python_ok pypdfium_ok epubcheck_ok conda_ok torch_ok
    marker_ok="no"; pandoc_ok="no"; python_ok="no"; pypdfium_ok="no"; epubcheck_ok="no"; conda_ok="no"; torch_ok="no"

    # Required tools: marker_single (OCR), pandoc (EPUB), python3 (metadata)
    command -v marker_single &>/dev/null && marker_ok="yes"
    command -v pandoc &>/dev/null && pandoc_ok="yes"
    command -v python3 &>/dev/null && python_ok="yes"

    # Optional tools: pypdfium2 (metadata), epubcheck (validation), conda (env), torch (GPU)
    command -v epubcheck &>/dev/null && epubcheck_ok="yes"
    command -v conda &>/dev/null && conda_ok="yes"
    python3 -c "import pypdfium2" &>/dev/null && pypdfium_ok="yes"
    python3 -c "import torch" &>/dev/null && torch_ok="yes"

    echo "Requirements:"
    echo "  marker_single   $marker_ok   (required)"
    echo "  pandoc          $pandoc_ok   (required)"
    echo "  python3         $python_ok   (required)"
    echo "  pypdfium2       $pypdfium_ok   (optional — PDF metadata)"
    echo "  epubcheck       $epubcheck_ok   (optional — EPUB validation)"
    echo "  conda           $conda_ok   (optional — env activation)"
    echo "  torch           $torch_ok   (optional — GPU acceleration)"

    local missing_required=0
    [[ "$marker_ok" == "no" ]] && missing_required=1
    [[ "$pandoc_ok" == "no" ]] && missing_required=1
    [[ "$python_ok" == "no" ]] && missing_required=1

    if [[ "$missing_required" -eq 0 ]]; then
        echo "  Required requirements met: yes"
    else
        echo "  Required requirements met: no — install the missing required tools above"
    fi
}

# ─── Auto-detection helpers ───────────────────────────────────────────────────
# Compute the auto-detected defaults from GPU VRAM (shared by detection and help).
# detect_vram_mb: prints total VRAM in MB (0 if no GPU detected)
detect_vram_mb() {
    local vram_mb=0
    if command -v nvidia-smi &>/dev/null; then
        vram_mb=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
    elif command -v rocm-smi &>/dev/null; then
        local vram_bytes
        vram_bytes=$(rocm-smi --showmeminfo VRAM 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+')
        [[ -n "$vram_bytes" ]] && vram_mb=$(( vram_bytes / 1048576 ))
    elif command -v amdsmi &>/dev/null; then
        vram_mb=$(amdsmi --showmeminfo 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+' | awk '{print int($1/1048576)}')
    fi
    echo "${vram_mb:-0}"
}

# auto_parallel: SURYA_INFERENCE_PARALLEL default from VRAM
#   >= 16 GB → 8 workers, >= 8 GB → 4 workers, otherwise → 2 workers
auto_parallel() {
    local vram_mb
    vram_mb=$(detect_vram_mb)
    if [[ "$vram_mb" -ge 16384 ]]; then echo 8
    elif [[ "$vram_mb" -ge 8192 ]]; then echo 4
    else echo 2
    fi
}

# auto_batch_size: DETECTOR_BATCH_SIZE default from VRAM
#   >= 16 GB → 64, >= 8 GB → 48, >= 4 GB → 32, otherwise → 16
auto_batch_size() {
    local vram_mb
    vram_mb=$(detect_vram_mb)
    if [[ "$vram_mb" -ge 16384 ]]; then echo 64
    elif [[ "$vram_mb" -ge 8192 ]]; then echo 48
    elif [[ "$vram_mb" -ge 4096 ]]; then echo 32
    else echo 16
    fi
}

# ─── Step 2: Hardware auto-detection ──────────────────────────────────────────
# Detects CPU cores, RAM, and GPU VRAM, and fills in sensible defaults for
# SURYA_INFERENCE_PARALLEL, DETECTOR_BATCH_SIZE, and thread counts — but only
# when the user hasn't already set them (via CLI option or environment).
detect_hardware() {
    local cores ram_mb vram_mb gpu_name

    # CPU: core count
    cores=$(nproc 2>/dev/null || echo 1)

    # RAM: total memory in MB
    ram_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)

    # GPU: detect vendor and VRAM via the appropriate tool
    vram_mb=0
    gpu_name=""

    if command -v nvidia-smi &>/dev/null; then
        gpu_name=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)
        vram_mb=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
    elif command -v rocm-smi &>/dev/null; then
        gpu_name=$(rocm-smi --showproductname 2>/dev/null | grep 'Card Series' | sed 's/.*Card Series: *//' | tr -d '\t' | head -1)
        local vram_bytes
        vram_bytes=$(rocm-smi --showmeminfo VRAM 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+')
        if [[ -n "$vram_bytes" ]]; then
            vram_mb=$(( vram_bytes / 1048576 ))
        fi
    elif command -v amdsmi &>/dev/null; then
        gpu_name="AMD GPU"
        vram_mb=$(amdsmi --showmeminfo 2>/dev/null | grep -oE 'VRAM Total Memory \(B\): [0-9]+' | head -1 | grep -oE '[0-9]+' | awk '{print int($1/1048576)}')
    fi

    local gpu_desc="no GPU detected"
    if [[ -n "$gpu_name" ]]; then
        gpu_desc="$gpu_name"
    fi
    if [[ "$vram_mb" -gt 0 ]]; then
        gpu_desc="$gpu_desc (${vram_mb} MB VRAM)"
    fi

    echo "Hardware:  $cores CPU cores, ${ram_mb} MB RAM, $gpu_desc"

    # SURYA_INFERENCE_PARALLEL — parallel inference workers
    # Respect an existing environment value if the user didn't pass --parallel
    if [[ -z "$PARALLEL" && -n "$ENV_SURYA_PARALLEL" ]]; then
        PARALLEL="$ENV_SURYA_PARALLEL"
    fi
    # Otherwise auto-detect from VRAM (>= 16 GB → 8, >= 8 GB → 4, else → 2)
    if [[ -z "$PARALLEL" ]]; then
        if [[ "$vram_mb" -ge 16384 ]]; then
            PARALLEL=8
        elif [[ "$vram_mb" -ge 8192 ]]; then
            PARALLEL=4
        elif [[ "$vram_mb" -ge 4096 ]]; then
            PARALLEL=2
        else
            PARALLEL=2
        fi
    fi

    # DETECTOR_BATCH_SIZE — pages per detection batch
    # Respect an existing environment value if the user didn't pass --detector-batch-size
    if [[ -z "$DETECTOR_BATCH_SIZE" && -n "$ENV_DETECTOR_BATCH_SIZE" ]]; then
        DETECTOR_BATCH_SIZE="$ENV_DETECTOR_BATCH_SIZE"
    fi
    # Otherwise auto-detect from VRAM (>= 16 GB → 64, >= 8 GB → 48, >= 4 GB → 32, else → 16)
    if [[ -z "$DETECTOR_BATCH_SIZE" ]]; then
        if [[ "$vram_mb" -ge 16384 ]]; then
            DETECTOR_BATCH_SIZE=64
        elif [[ "$vram_mb" -ge 8192 ]]; then
            DETECTOR_BATCH_SIZE=48
        elif [[ "$vram_mb" -ge 4096 ]]; then
            DETECTOR_BATCH_SIZE=32
        else
            DETECTOR_BATCH_SIZE=16
        fi
    fi

    # Thread counts — respect existing env vars, otherwise use all cores
    if [[ -z "${OMP_NUM_THREADS:-}" ]]; then
        export OMP_NUM_THREADS="$cores"
    fi
    if [[ -z "${MKL_NUM_THREADS:-}" ]]; then
        export MKL_NUM_THREADS="$cores"
    fi
    if [[ -z "${OPENBLAS_NUM_THREADS:-}" ]]; then
        export OPENBLAS_NUM_THREADS="$cores"
    fi

    echo "Threads:   OMP/MKL/OPENBLAS = ${OMP_NUM_THREADS} (cores: $cores)"
    echo "Parallel:  $PARALLEL  |  Detector batch: $DETECTOR_BATCH_SIZE  |  DPI: $DPI"
    echo ""
}

# ─── Step 3: Command-line option parsing ──────────────────────────────────────
# Capture pre-existing environment values so we can respect them later
ENV_SURYA_PARALLEL="${SURYA_INFERENCE_PARALLEL:-}"
ENV_DETECTOR_BATCH_SIZE="${DETECTOR_BATCH_SIZE:-}"

# Defaults (empty = auto-detect; DPI has a fixed default)
WINDOW="off"
PARALLEL=""
DPI=96
DETECTOR_BATCH_SIZE=""
OUTPUT_ARG=""
DRY_RUN=false
VERBOSE=false

# Parse options (both "--opt value" and "--opt=value" forms)
while [[ $# -gt 0 ]]; do
    case "$1" in
        --window)
            WINDOW="${2:?--window requires a name}"
            shift 2
            ;;
        --window=*)
            WINDOW="${1#*=}"
            shift
            ;;
        --parallel)
            PARALLEL="${2:?--parallel requires a number}"
            shift 2
            ;;
        --parallel=*)
            PARALLEL="${1#*=}"
            shift
            ;;
        --dpi)
            DPI="${2:?--dpi requires a number}"
            shift 2
            ;;
        --dpi=*)
            DPI="${1#*=}"
            shift
            ;;
        --detector-batch-size)
            DETECTOR_BATCH_SIZE="${2:?--detector-batch-size requires a number}"
            shift 2
            ;;
        --detector-batch-size=*)
            DETECTOR_BATCH_SIZE="${1#*=}"
            shift
            ;;
        --output)
            OUTPUT_ARG="${2:?--output requires a directory}"
            shift 2
            ;;
        --output=*)
            OUTPUT_ARG="${1#*=}"
            shift
            ;;
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --verbose|-v)
            VERBOSE=true
            shift
            ;;
        --version|-V)
            echo "pdfs-to-epub.sh $VERSION"
            exit 0
            ;;
        --help|-h)
            print_help
            exit 0
            ;;
        --)
            # Everything after "--" is positional
            shift
            break
            ;;
        -*)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
        *)
            # First positional argument — stop parsing options
            break
            ;;
    esac
done

# No arguments at all: show help and exit
if [[ $# -eq 0 ]]; then
    print_help
    exit 0
fi

# Verbose helper — prints extra debug output when --verbose is given
verbose() {
    if [[ "$VERBOSE" == true ]]; then
        echo "  [verbose] $*"
    fi
    return 0
}

verbose "options: window=$WINDOW parallel=${PARALLEL:-auto} dpi=$DPI detector_batch_size=${DETECTOR_BATCH_SIZE:-auto} output=${OUTPUT_ARG:-<default>} dry_run=$DRY_RUN verbose=$VERBOSE"

# Step 2: Auto-detect hardware and fill in unset parameters
detect_hardware

# Step 3: Check that required software is installed
check_requirements
echo ""

# ─── Step 4: Resolve source and output directories ──────────────────────────────
# Positional output dir wins over --output; --output wins over default
SOURCE_DIR="${1:?Usage: $0 [options] <source_dir> [output_dir]}"
OUTPUT_DIR="${2:-$OUTPUT_ARG}"

# Map the window name to its end hour (exclusive). All windows start at midnight.
#   default  → 00:00–06:59 (end hour 7)
#   economy7 → 00:00–07:59 (end hour 8)
#   off      → no pause (end hour 24)
case "$WINDOW" in
    default)   WINDOW_END_HOUR=7 ;;
    economy7)  WINDOW_END_HOUR=8 ;;
    off|none)  WINDOW_END_HOUR=24 ;;
    *)
        echo "Unknown window: $WINDOW (known: default, economy7, off)" >&2
        exit 2
        ;;
esac

# Allow passing a single PDF file as the source argument — use its folder
if [[ -f "$SOURCE_DIR" ]]; then
    SOURCE_DIR="$(cd "$(dirname "$SOURCE_DIR")" && pwd)"
fi

# Resolve SOURCE_DIR to an absolute path
SOURCE_DIR="$(cd "$SOURCE_DIR" && pwd)"

# Default: Markdown files in a subfolder "output" within the source folder
if [[ -z "$OUTPUT_DIR" ]]; then
    OUTPUT_DIR="$SOURCE_DIR/output"
fi

# Create the output folder and resolve it to an absolute path (skipped in dry-run)
if [[ "$DRY_RUN" == false ]]; then
    mkdir -p "$OUTPUT_DIR"
    OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd)"
fi

# Whether an explicit output folder was given (controls EPUB location)
EXPLICIT_OUTPUT=false
if [[ -n "${2:-}" || -n "$OUTPUT_ARG" ]]; then
    EXPLICIT_OUTPUT=true
fi

# Print the resolved configuration
echo "Source:  $SOURCE_DIR"
echo "Output:  $OUTPUT_DIR"
if [[ "$EXPLICIT_OUTPUT" == false ]]; then
    echo "EPUBs:   same folder as source PDF (default)"
fi
echo "Window:  $WINDOW (00:00–$(printf '%02d:59' "$((WINDOW_END_HOUR - 1))"))"
echo ""

# ─── Helper: Extract PDF metadata and write it as YAML front matter ────────────
# Uses PyPDFium2 (a fast C-based PDF parser) to read the metadata dictionary.
#
# For a PDF named "The_Gulag_Archipelago.pdf", this would output:
#   ---
#   title: "The Gulag Archipelago"
#   author: "Alexander Solzhenitsyn"
#   publisher: "Oxford University Press"
#   lang: en
#   date: "2026-12-22"
#   ---
#   # The title of the book
#   ...
#
# Args:
#   $1 — path to the source PDF
#   $2 — path to the Markdown file to prepend front matter to
inject_metadata() {
    local pdf="$1"
    local md="$2"

    # Strip XML-invalid control characters so Pandoc/epubcheck don't fail
    python3 -c 'import re,sys; p=sys.argv[1]; d=open(p,"rb").read(); d=re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", d); open(p,"wb").write(d)' "$md"

    # Skip if frontmatter already exists
    if head -1 "$md" | grep -q '^---'; then
        return
    fi

    # Write the front matter to a temp file, then prepend it to the Markdown
    local tmp
    tmp="$(mktemp)"
    trap 'rm -f "$tmp"' RETURN

    python3 "$SCRIPT_DIR/lib/extract_pdf_meta.py" "$pdf" > "$tmp"

    cat "$tmp" "$md" > "${md}.tmp" && mv "${md}.tmp" "$md"
    echo "            metadata injected"
}

# ─── Helper: Generate an EPUB from a Markdown file ────────────────────────────
# Converts a single Markdown file to EPUB3 format.
#
# Pandoc options:
#   --from=gfm          Input format: GitHub Flavored Markdown
#   --to=epub3          Output format: EPUB3
#   --output=X          Write to the given file
#   --resource-path=Y   Look for images in directory Y
#   --toc               Generate a table of contents
#   --toc-depth=2       Two-level hierarchical TOC
#   --split-level=1     Split long chapters at fixed width
#
# If epubcheck is available, it reports any warnings.
#
# Args:
#   $1 — path to the Markdown file
#   $2 — path to the EPUB file (default: same name as the Markdown, .epub)
make_epub() {
    local md_file="$1"
    local epub_file="${2:-${md_file%.md}.epub}"

    # Skip if the EPUB already exists
    if [[ -f "$epub_file" ]]; then
        echo "  [EPUB SKIP] $(basename "$epub_file")"
        return
    fi

    # Capture pandoc's stderr to a temp file
    local err_log
    err_log="$(mktemp)"
    trap 'rm -f "$err_log"' RETURN

    # Run pandoc; capture its exit code (don't let set -e kill the script)
    local pandoc_status=0
    pandoc "$md_file" \
        --from=gfm \
        --to=epub3 \
        --output="$epub_file" \
        --resource-path="$(dirname "$md_file")" \
        --toc \
        --toc-depth=2 \
        --split-level=1 \
        2>"$err_log" || pandoc_status=$?

    local status="✓"

    # Report pandoc failure, or epubcheck warnings if the EPUB is invalid
    # NOTE: epubcheck may report RSC-012 fragment-identifier warnings (toc.ncx / nav.xhtml).
    # These are non-fatal and can be ignored — they do not affect EPUB readability.
    if [[ $pandoc_status -ne 0 ]]; then
        status="✗"
    elif command -v epubcheck &>/dev/null; then
        if ! epubcheck "$epub_file" &>/dev/null; then
            status="⚠"
        fi
    fi

    echo "  [EPUB $status] $(basename "$epub_file")"
}

# ─── Helper: Sleep until the next processing window opens ──────────────────────
#
# The script pauses when it's past the window end hour until the next window
# opens (midnight). This keeps the computer "unbothered" at night while
# waking at dawn for reading.
#
# Note: the sleep is enabled — conversion pauses outside the processing window.
#
# Args:
#   $1 — remaining number of PDFs still to process (used for progress display)
wait_for_window() {
    if [[ "$DRY_RUN" == true ]]; then
        return
    fi
    local now_hour
    now_hour=$(date +%H)

    # Only pause if it's currently outside the window (hour >= window end)
    if (( 10#$now_hour >= WINDOW_END_HOUR )); then
        # Calculate seconds until midnight (start of next window)
        local wait_secs
        wait_secs=$(( 86400 - (10#$now_hour * 3600 + 10#$(date +%M) * 60 + 10#$(date +%S)) ))

        local remaining="${@:1}"
        local remaining_total
        remaining_total=$(( total - count - skipped ))

        echo "  [PAUSE] Converted $window_count file(s) this window."
        echo "          $remaining_total PDF(s) remaining in queue."
        echo "          Outside processing window (00:00–$(printf '%02d:59' "$((WINDOW_END_HOUR - 1))")). Sleeping $((wait_secs / 3600))h $(( (wait_secs % 3600) / 60 ))m…"
        sleep "$wait_secs"
        window_count=0
    fi
}

# ─── Step 5: Main processing loop ──────────────────────────────────────────────
echo ""
echo "=== Phase 1: Converting PDFs to Markdown (OCR) ==="
echo ""

# Count all PDF files (case-insensitive match, null-separated)
total=$(find "$SOURCE_DIR" -iname '*.pdf' -print0 | tr -cd '\0' | wc -c)
echo "Found $total PDF(s) in $SOURCE_DIR"
echo ""

# Pre-scan: count already-converted PDFs (those with matching .md file)
already_converted=0
while IFS= read -r -d '' pdf; do
    rel_path="${pdf#"$SOURCE_DIR"/}"
    base="$(basename "$pdf" .pdf)"
    if [[ -f "$OUTPUT_DIR/$(dirname "$rel_path")/$base/$base.md" ]]; then
        ((already_converted++)) || true
    fi
done < <(find "$SOURCE_DIR" -iname '*.pdf' -print0 | sort -z)

echo "Already converted: $already_converted / $total"
echo ""

# Counters: converted this run, skipped (already done), window count, total
count=0
skipped=$already_converted
window_count=0
total_converted=0

# Process each PDF in sorted order (by full path)
while IFS= read -r -d '' pdf; do
    # Sleep until processing window opens
    wait_for_window "$((total - count - skipped))"

    # Compute the relative path and base name of this PDF
    rel_path="${pdf#"$SOURCE_DIR"/}"
    base="$(basename "$pdf" .pdf)"

    # Create output directory for this book
    out_dir="$OUTPUT_DIR/$(dirname "$rel_path")"

    md_file="$out_dir/$base/$base.md"

    # EPUB location: next to the Markdown if an explicit output folder was given,
    # otherwise in the same folder as the source PDF (default)
    if [[ "$EXPLICIT_OUTPUT" == true ]]; then
        epub_file="$out_dir/$base/$base.epub"
    else
        epub_file="$(dirname "$pdf")/$base.epub"
    fi

    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    verbose "pdf: $pdf"
    verbose "md:  $md_file"
    verbose "epub: $epub_file"

    if [[ "$DRY_RUN" == true ]]; then
        if [[ -f "$md_file" ]]; then
            ((skipped++)) || true
            echo "  [DRY-RUN] would skip (already converted) and generate EPUB: $(basename "$epub_file")"
        else
            ((count++)) || true
            echo "  [DRY-RUN] would run marker_single (Surya OCR) on: $rel_path"
            echo "  [DRY-RUN] would inject PDF metadata into $(basename "$md_file")"
            echo "  [DRY-RUN] would generate EPUB: $(basename "$epub_file")"
        fi
        continue
    fi

    mkdir -p "$out_dir"

    # Skip if the Markdown already exists — just generate the EPUB
    if [[ -f "$md_file" ]]; then
        ((skipped++)) || true
        echo "  [SKIPPED] $rel_path"
        # Generate EPUB in background so we keep processing
        make_epub "$md_file" "$epub_file" &
        continue
    fi

    # Prepare OCR output directory
    # Marker outputs: .md (text), .mdc (structure), .mdn (navigation)
    # marker_single writes <output_dir>/<base>/<base>.md, so pass out_dir
    mdc_dir="$out_dir"
    mkdir -p "$mdc_dir"

    echo "  [CONVERT] $rel_path"
    verbose "marker_single: SURYA_INFERENCE_PARALLEL=$PARALLEL DETECTOR_BATCH_SIZE=$DETECTOR_BATCH_SIZE SURYA_OCR_DPI=$DPI SURYA_LAYOUT_DPI=$DPI SURYA_DETECTOR_DPI=$DPI"

    # OCR: Use Surya with GPU acceleration via marker_single
    # marker_single is a command-line tool that wraps Surya's inference engine
    # SURYA_INFERENCE_PARALLEL → use all available GPU cores for OCR
    # SURYA_OCR_DPI           → text OCR resolution
    # SURYA_LAYOUT_DPI        → layout prediction resolution
    # SURYA_DETECTOR_DPI      → image detection resolution
    # --strip_existing_ocr    → remove any previous OCR layer
    SURYA_INFERENCE_KEEP_ALIVE=true \
    SURYA_INFERENCE_PARALLEL="$PARALLEL" \
    DETECTOR_BATCH_SIZE="$DETECTOR_BATCH_SIZE" \
    SURYA_OCR_DPI="$DPI" \
    SURYA_DETECTOR_DPI="$DPI" \
    SURYA_LAYOUT_DPI="$DPI" \
    marker_single "$pdf" \
        --strip_existing_ocr \
        --output_dir "$mdc_dir" \
        || true

    # Check if OCR produced text
    if [[ -f "$md_file" ]]; then
        ((count++)) || true
        ((window_count++)) || true
        ((total_converted++)) || true

        # Extract and inject metadata from the original PDF
        inject_metadata "$pdf" "$md_file"

        # Generate EPUB in background (non-blocking)
        make_epub "$md_file" "$epub_file" &
    else
        echo "  [WARN]    Expected $md_file but got no text output."
    fi

done < <(find "$SOURCE_DIR" -iname '*.pdf' -print0 | sort -z)

# ─── Step 6: Wait for background EPUB jobs ────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
if [[ "$DRY_RUN" == true ]]; then
    echo "Dry run — no EPUB generation."
else
    echo "Waiting for EPUB generation (up to 3 hours)…"
    wait || true
fi

# ─── Step 7: Print the summary ────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
if [[ "$DRY_RUN" == true ]]; then
    echo "✅ Dry run complete — nothing was converted."
else
    echo "✅ Conversion complete!"
fi
if [[ "$DRY_RUN" == true ]]; then
    echo "   Would convert:     $count"
    echo "   Already converted: $skipped"
else
    echo "   Total converted:   $total_converted"
    echo "   Skipped (done):    $skipped"
fi
echo "   This window:       $window_count"
echo ""
if [[ "$EXPLICIT_OUTPUT" == true ]]; then
    echo "   EPUBs saved to:    $OUTPUT_DIR"
else
    echo "   EPUBs saved to:    same folder as source PDF (default)"
fi
echo "   Markdowns:         $SOURCE_DIR → $OUTPUT_DIR (organized)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
