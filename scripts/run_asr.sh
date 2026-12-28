#!/usr/bin/env bash
# Run the local whisper.cpp ASR worker with resumable, parallel defaults.
#
# Any arguments are passed through to `python -m workers.transcribe_whisper_cpp` and
# override the defaults below (argparse keeps the last occurrence of a flag).
#
# Examples:
#   scripts/run_asr.sh                                           # everything that needs ASR
#   scripts/run_asr.sh --jurisdiction Melrose --include-pending  # one jurisdiction
#   scripts/run_asr.sh --limit 20 --max-minutes 30               # a short trial run
#
# The log file defaults to data/asr_run.log; set ASR_RUN_LOG to change it.
set -euo pipefail
cd "$(dirname "$0")/../backend"
source .venv/bin/activate

LOG="${ASR_RUN_LOG:-../data/asr_run.log}"
mkdir -p "$(dirname "$LOG")"
echo "=== ASR run started $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" | tee -a "$LOG"

export PYTHONUNBUFFERED=1

# On macOS, keep the machine awake for the run. Skipped where caffeinate is missing.
RUNNER=()
if command -v caffeinate >/dev/null 2>&1; then
  RUNNER=(caffeinate -dims)
fi

${RUNNER[@]+"${RUNNER[@]}"} python -m workers.transcribe_whisper_cpp \
  --max-minutes 90 \
  --batch-size 50 \
  --download-workers 4 \
  --transcribe-workers 2 \
  --max-attempts 5 \
  --retry-failed \
  "$@" \
  2>&1 | tee -a "$LOG"
