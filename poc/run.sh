#!/usr/bin/env bash
# One-command P0 reproduction: build Servo probe, install Chromium + fixtures, run the benchmark.
# Prerequisites: rustup (stable >= 1.85), uv, Node >= 20 with npm, macOS or Linux, ~5 GB free
# under $P0_CACHE (default: <repo>/.p0-cache) for the build; run output goes under $RENDERSIFT_WORK_DIR
# (unset: the system temp dir). Usage: ./poc/run.sh [extra args for p0.run, e.g. --quick]
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export P0_CACHE="${P0_CACHE:-$REPO/.p0-cache}"
export CARGO_TARGET_DIR="$P0_CACHE/target"
export PLAYWRIGHT_BROWSERS_PATH="$P0_CACHE/pw-browsers"
export NEXT_TELEMETRY_DISABLED=1
mkdir -p "$P0_CACHE"

step() { printf '\n==> %s\n' "$*"; }
need() { command -v "$1" >/dev/null || { echo "missing prerequisite: $1" >&2; exit 1; }; }
need cargo; need uv; need npm

step "Build Servo probe (servo crate =0.8.0; first build is slow: compiles all of Servo; not timed in P0)"
cargo build --release --locked --manifest-path "$REPO/poc/servo-render/Cargo.toml"

step "Python harness deps + Playwright Chromium"
(cd "$REPO/poc/harness" && uv sync --frozen && uv run playwright install chromium)

step "Build fixture apps (React/Vite, Vue, Next.js)"
(cd "$REPO/poc/fixtures/apps" && npm ci --no-audit --no-fund && npm run build)

step "Run benchmark"
start=$(date +%s)
(cd "$REPO/poc/harness" && uv run python -m p0.run "$@")
echo "benchmark wall-clock: $(( $(date +%s) - start ))s; results in poc/results/, images in docs/p0-assets/"
