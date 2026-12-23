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
#   --parallel <n>           SURYA_INFERENCE_PARALLEL (default: auto-detected)
#   --dpi <n>                SURYA_OCR/LAYOUT/DETECTOR DPI (default: 96)
#   --detector-batch-size <n>  DETECTOR_BATCH_SIZE (default: auto-detected)
#   --output <dir>           Output directory for Markdown files.
#                           Default: a subfolder "output" within the source folder.
#   --settings <path>        Path to the settings.yaml file to read defaults from.
#                           Default: <repo>/settings.yaml
#   --dry-run                Print what would be done without doing it.
#   --verbose                Print extra debug output (env vars, per-PDF actions).
#   --version                Print the version and exit.
#   --help                   Show this help
#
# By default (no output folder specified), Markdown files are generated in a
# subfolder "output" within the source folder, and the EPUB is generated in the
# same folder as the source PDF.
#
# This script is a thin wrapper: all pipeline orchestration lives in
# lib/pipeline.py (shared with the GUI). Bash keeps only:
#   - conda activation
#   - window-pausing (wait_for_window)
#   - background EPUB jobs (make_epub &)
#
# Prerequisites:
#   - marker_single installed (with Surya OCR/GPU support)
#   - Pandoc installed (with epub3 and HTML5 image support)
#   - Optional: PyPDFium2 for metadata extraction
#   - Optional: epubcheck for EPUB validation

# Exit on error, on unset variable, and on pipe failure (strict mode)
set -euo pipefail

# Absolute path of the script's own directory (used to locate helper scripts)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ─── Version ─────────────────────────────────────────────────────────────────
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
CONDA_ENV="markerpdf"
if [[ "${CONDA_DEFAULT_ENV:-}" != "$CONDA_ENV" ]] && ! command -v marker_single &>/dev/null; then
    echo "Not in conda env '$CONDA_ENV' — attempting to activate…"

    CONDA_SH=""
    for candidate in "$HOME/miniconda3/etc/profile.d/conda.sh" "$HOME/anaconda3/etc/profile.d/conda.sh" "$HOME/miniforge3/etc/profile.d/conda.sh" "$HOME/mambaforge/etc/profile.d/conda.sh" "$HOME/.conda/etc/profile.d/conda.sh"; do
        if [[ -f "$candidate" ]]; then
            CONDA_SH="$candidate"
            break
        fi
    done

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

    if ! command -v marker_single &>/dev/null; then
        echo "WARNING: marker_single not found in PATH — OCR will likely fail." >&2
        echo "         Activate the env manually: conda activate $CONDA_ENV" >&2
    fi
fi

# ─── Help page ────────────────────────────────────────────────────────────────
print_help() {
    cat <<HELP
Usage: ./pdfs-to-epub.sh [options] <source_dir> [output_dir]

Arguments:
  <source_dir>              Folder containing the PDFs (or a single PDF file).
                            (required)
  [output_dir]              Folder for Markdown files.
                            Default: a subfolder "output" within the source folder.

Options:
  --window <name>           Processing window: "off" (no pause),
                           "default" (00:00-06:59), or "economy7" (00:00-07:59,
                           midnight-8am). Default: off
  --parallel <n>            SURYA_INFERENCE_PARALLEL — parallel inference workers.
                            Default: auto-detected
  --dpi <n>                 SURYA_OCR/LAYOUT/DETECTOR DPI.
                            Default: 96
  --detector-batch-size <n> DETECTOR_BATCH_SIZE — pages per detection batch.
                            Default: auto-detected
  --output <dir>            Output directory for Markdown files.
                            Default: a subfolder "output" within the source folder.
  --settings <path>         Path to the settings.yaml file to read defaults from.
                            Default: <repo>/settings.yaml
  --dry-run                Print what would be done without doing it.
  --verbose                Print extra debug output (env vars, per-PDF actions).
  --version                Print the version and exit.
  --help                   Show this help

By default (no output folder specified), Markdown files are generated in a
subfolder "output" within the source folder, and the EPUB is generated in the
same folder as the source PDF.

Example:
  ./pdfs-to-epub.sh --window economy7 /path/to/pdfs ./output
  ./pdfs-to-epub.sh /path/to/pdfs
HELP
}

# ─── Step 3: Command-line option parsing ──────────────────────────────────────
WINDOW="off"
PARALLEL=""
DPI=96
DPI_EXPLICIT=false
DETECTOR_BATCH_SIZE=""
OUTPUT_ARG=""
SETTINGS_FILE=""
DRY_RUN=false
VERBOSE=false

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
            DPI_EXPLICIT=true
            shift 2
            ;;
        --dpi=*)
            DPI="${1#*=}"
            DPI_EXPLICIT=true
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
        --settings)
            SETTINGS_FILE="${2:?--settings requires a path}"
            shift 2
            ;;
        --settings=*)
            SETTINGS_FILE="${1#*=}"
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
            shift
            break
            ;;
        -*)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
        *)
            break
            ;;
    esac
done

# No arguments at all: show help and exit
if [[ $# -eq 0 ]]; then
    print_help
    exit 0
fi

# Verbose helper
verbose() {
    if [[ "$VERBOSE" == true ]]; then
        echo "  [verbose] $*"
    fi
    return 0
}

verbose "options: window=$WINDOW parallel=${PARALLEL:-auto} dpi=$DPI detector_batch_size=${DETECTOR_BATCH_SIZE:-auto} output=${OUTPUT_ARG:-<default>} dry_run=$DRY_RUN verbose=$VERBOSE"

# ─── Step 2: Hardware detection (delegated to lib/pipeline.py) ─────────────────
HW_JSON="$(python3 -m lib.pipeline --detect 2>/dev/null)"
HW_CORES=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['cores'])" "$HW_JSON")
HW_RAM=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['ram_mb'])" "$HW_JSON")
HW_VRAM=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['vram_mb'])" "$HW_JSON")
HW_GPU=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['gpu_name'])" "$HW_JSON")
HW_PARALLEL=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['parallel'])" "$HW_JSON")
HW_BATCH=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['detector_batch_size'])" "$HW_JSON")

# Respect an existing environment value if the user didn't pass --parallel/--detector-batch-size
ENV_SURYA_PARALLEL="${SURYA_INFERENCE_PARALLEL:-}"
ENV_DETECTOR_BATCH_SIZE="${DETECTOR_BATCH_SIZE:-}"

# Shared settings.yaml defaults (gitignored) — CLI option > env var > settings.yaml > auto-detect
if [[ -n "$SETTINGS_FILE" ]]; then
    SETTINGS_JSON="$(python3 -m lib.pipeline --settings --settings-file "$SETTINGS_FILE" 2>/dev/null)"
else
    SETTINGS_JSON="$(python3 -m lib.pipeline --settings 2>/dev/null)"
fi
SETTINGS_PARALLEL=$(python3 -c "import json,sys; v=json.loads(sys.argv[1])['parallel']; print(v if v else '')" "$SETTINGS_JSON")
SETTINGS_DPI=$(python3 -c "import json,sys; v=json.loads(sys.argv[1])['dpi']; print(v if v else '')" "$SETTINGS_JSON")
SETTINGS_BATCH=$(python3 -c "import json,sys; v=json.loads(sys.argv[1])['detector_batch_size']; print(v if v else '')" "$SETTINGS_JSON")
SETTINGS_OUTPUT=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['output_dir'] or '')" "$SETTINGS_JSON")

if [[ -z "$PARALLEL" && -n "$ENV_SURYA_PARALLEL" ]]; then
    PARALLEL="$ENV_SURYA_PARALLEL"
elif [[ -z "$PARALLEL" && -n "$SETTINGS_PARALLEL" ]]; then
    PARALLEL="$SETTINGS_PARALLEL"
elif [[ -z "$PARALLEL" ]]; then
    PARALLEL="$HW_PARALLEL"
fi

if [[ -z "$DETECTOR_BATCH_SIZE" && -n "$ENV_DETECTOR_BATCH_SIZE" ]]; then
    DETECTOR_BATCH_SIZE="$ENV_DETECTOR_BATCH_SIZE"
elif [[ -z "$DETECTOR_BATCH_SIZE" && -n "$SETTINGS_BATCH" ]]; then
    DETECTOR_BATCH_SIZE="$SETTINGS_BATCH"
elif [[ -z "$DETECTOR_BATCH_SIZE" ]]; then
    DETECTOR_BATCH_SIZE="$HW_BATCH"
fi

# DPI: CLI option > settings.yaml > 96
if [[ "$DPI_EXPLICIT" == false && -n "$SETTINGS_DPI" ]]; then
    DPI="$SETTINGS_DPI"
fi

# Thread counts — respect existing env vars, otherwise use all cores
if [[ -z "${OMP_NUM_THREADS:-}" ]]; then
    export OMP_NUM_THREADS="$HW_CORES"
fi
if [[ -z "${MKL_NUM_THREADS:-}" ]]; then
    export MKL_NUM_THREADS="$HW_CORES"
fi
if [[ -z "${OPENBLAS_NUM_THREADS:-}" ]]; then
    export OPENBLAS_NUM_THREADS="$HW_CORES"
fi

echo "Hardware:  $HW_CORES CPU cores, ${HW_RAM} MB RAM, $HW_GPU (${HW_VRAM} MB VRAM)"
echo "Threads:   OMP/MKL/OPENBLAS = ${OMP_NUM_THREADS} (cores: $HW_CORES)"
echo "Parallel:  $PARALLEL  |  Detector batch: $DETECTOR_BATCH_SIZE  |  DPI: $DPI"
echo ""

# ─── Step 4: Resolve source and output directories ──────────────────────────────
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

# Default: settings.yaml output_dir > subfolder "output" within the source folder
if [[ -z "$OUTPUT_DIR" && -n "$SETTINGS_OUTPUT" ]]; then
    OUTPUT_DIR="$SETTINGS_OUTPUT"
fi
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
if [[ -n "${2:-}" || -n "$OUTPUT_ARG" || -n "$SETTINGS_OUTPUT" ]]; then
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

# ─── Helper: Sleep until the next processing window opens ──────────────────────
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

        local remaining_total
        remaining_total=$(( total - count - skipped ))

        echo "  [PAUSE] Converted $window_count file(s) this window."
        echo "          $remaining_total PDF(s) remaining in queue."
        echo "          Outside processing window (00:00–$(printf '%02d:59' "$((WINDOW_END_HOUR - 1))")). Sleeping $((wait_secs / 3600))h $(( (wait_secs % 3600) / 60 ))m…"
        sleep "$wait_secs"
        window_count=0
    fi
}

# ─── Helper: Background EPUB job (via lib/epub.py) ─────────────────────────────
# Track PIDs of background EPUB jobs so we can wait on them and report failures
EPUB_PIDS=()

make_epub_bg() {
    local md_file="$1"
    local epub_file="$2"
    python3 -m lib.epub "$md_file" --output "$epub_file" &
    EPUB_PIDS+=($!)
}

# Trap Ctrl-C / SIGTERM: kill background EPUB jobs and exit cleanly
# (otherwise they are orphaned or killed mid-write with no cleanup)
trap 'echo ""; echo "Interrupted — killing background EPUB jobs…"; kill "${EPUB_PIDS[@]}" 2>/dev/null; exit 130' INT TERM

# ─── Step 5: Main processing loop (orchestration in lib/pipeline.py) ───────────
LIST_JSON="$(python3 -m lib.pipeline --list --source "$SOURCE_DIR" --output "$OUTPUT_DIR" 2>/dev/null)"
total=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['total'])" "$LIST_JSON")
already_converted=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['already_converted'])" "$LIST_JSON")

echo "=== Phase 1: Converting PDFs to Markdown (OCR) ==="
echo ""
echo "Found $total PDF(s) in $SOURCE_DIR"
echo "Already converted: $already_converted / $total"
echo ""

count=0
skipped=0
window_count=0
total_converted=0

# Process each PDF in sorted order (by full path)
while IFS= read -r pdf; do
    # Sleep until processing window opens
    wait_for_window

    # Compute paths + run per-PDF orchestration via lib/pipeline.py
    EXTRA_ARGS=()
    [[ "$EXPLICIT_OUTPUT" == true ]] && EXTRA_ARGS+=(--explicit-output)
    [[ "$DRY_RUN" == true ]] && EXTRA_ARGS+=(--dry-run)
    [[ "$VERBOSE" == true ]] && EXTRA_ARGS+=(--verbose)
    RESULT_JSON="$(python3 -m lib.pipeline --pdf "$pdf" --source "$SOURCE_DIR" --output "$OUTPUT_DIR" --parallel "$PARALLEL" --dpi "$DPI" --detector-batch-size "$DETECTOR_BATCH_SIZE" --cpu-cores "$HW_CORES" "${EXTRA_ARGS[@]}" 2>/dev/null)"

    status=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['status'])" "$RESULT_JSON")
    rel_path=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['rel_path'])" "$RESULT_JSON")
    md_file=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['md_file'])" "$RESULT_JSON")
    epub_file=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['epub_file'])" "$RESULT_JSON")
    already=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['already_converted'])" "$RESULT_JSON")

    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    if [[ "$status" == "dry-run" ]]; then
        if [[ "$already" == "True" ]]; then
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

    if [[ "$status" == "skipped" ]]; then
        ((skipped++)) || true
        echo "  [SKIPPED] $rel_path"
        # Generate EPUB in background so we keep processing
        make_epub_bg "$md_file" "$epub_file"
        continue
    fi

    if [[ "$status" == "failed" ]]; then
        echo "  [WARN]    $rel_path — OCR failed"
        continue
    fi

    # status == "converted"
    ((count++)) || true
    ((window_count++)) || true
    ((total_converted++)) || true

    echo "  [CONVERT] $rel_path"

    # Generate EPUB in background (non-blocking)
    make_epub_bg "$md_file" "$epub_file"

done < <(python3 -m lib.pipeline --list --source "$SOURCE_DIR" --output "$OUTPUT_DIR" 2>/dev/null | python3 -c "import json,sys; [print(p) for p in json.load(sys.stdin)['pdfs']]")

# ─── Step 6: Wait for background EPUB jobs ────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
if [[ "$DRY_RUN" == true ]]; then
    echo "Dry run — no EPUB generation."
else
    echo "Waiting for EPUB generation (up to 3 hours)…"
    epub_failures=0
    for pid in "${EPUB_PIDS[@]}"; do
        if ! wait "$pid"; then
            epub_failures=$((epub_failures + 1))
        fi
    done
    if [[ "$epub_failures" -gt 0 ]]; then
        echo "WARNING: $epub_failures EPUB job(s) failed." >&2
    fi
fi

# ─── Step 7: Print the summary ────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
if [[ "$DRY_RUN" == true ]]; then
    echo "✅ Dry run complete — nothing was converted."
    echo "   Would convert:     $count"
    echo "   Already converted: $skipped"
else
    echo "✅ Conversion complete!"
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
