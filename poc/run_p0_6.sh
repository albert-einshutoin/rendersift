#!/usr/bin/env bash
# One-command P0.6 reproduction: same setup as P0/P0.5, then the servo-render teardown study
# (every --teardown mode vs the 200 ms baseline and vs P0.5) + analysis.
# Usage: ./poc/run_p0_6.sh [--quick] [--out DIR] [--phases seq,diag,tput] [--modes fixed200,none,...]
# Needs the committed P0.5 results and their PNG work dir (run `make p0_5` first on a fresh machine).
# Run output and servo-render temp files go under $RENDERSIFT_WORK_DIR (unset: the system temp dir).
# Crash retries per job: --max-retries N or $RENDERSIFT_MAX_RETRIES (default 1). See docs/p0_7-crash-retry.md.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export P0_CACHE="${P0_CACHE:-$REPO/.p0-cache}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$P0_CACHE/target}"
export P0_SERVO_BIN="${P0_SERVO_BIN:-$CARGO_TARGET_DIR/release/servo-render}"
export PLAYWRIGHT_BROWSERS_PATH="$P0_CACHE/pw-browsers"
export NEXT_TELEMETRY_DISABLED=1
mkdir -p "$P0_CACHE"

step() { printf '\n==> %s\n' "$*"; }
need() { command -v "$1" >/dev/null || { echo "missing prerequisite: $1" >&2; exit 1; }; }
need cargo; need uv; need npm

step "Build Servo probe with the P0.6 --teardown modes (servo crate =0.8.0)"
cargo build --release --locked --manifest-path "$REPO/poc/servo-render/Cargo.toml"

step "Python harness deps + Playwright Chromium"
(cd "$REPO/poc/harness" && uv sync --frozen && uv run playwright install chromium)

step "Build fixture apps"
(cd "$REPO/poc/fixtures/apps" && npm ci --no-audit --no-fund && npm run build)

step "Run P0.6 teardown study + analysis"
start=$(date +%s)
(cd "$REPO/poc/harness" && uv run python -m p0_6.run "$@")
echo "P0.6 wall-clock: $(( $(date +%s) - start ))s; results in --out (default poc/results/p0_6/; --quick: printed above)"
