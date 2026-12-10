#!/usr/bin/env bash
# One-command P0.5 reproduction: same setup as P0 (Servo probe, Playwright Chromium, fixture apps),
# then the bug-detection benchmark + analysis. Usage: ./poc/run_p0_5.sh [--quick] [--out DIR]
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

step "Build Servo probe (servo crate =0.8.0; incremental after P0)"
cargo build --release --locked --manifest-path "$REPO/poc/servo-render/Cargo.toml"

step "Python harness deps + Playwright Chromium"
(cd "$REPO/poc/harness" && uv sync --frozen && uv run playwright install chromium)

step "Build fixture apps (React/Vite, Vue, Next.js; includes the P0.5 p5.html entries)"
(cd "$REPO/poc/fixtures/apps" && npm ci --no-audit --no-fund && npm run build)

step "Run P0.5 benchmark + analysis"
start=$(date +%s)
(cd "$REPO/poc/harness" && uv run python -m p0_5.run "$@")
echo "P0.5 wall-clock: $(( $(date +%s) - start ))s; results in poc/results/p0_5/, images in docs/p0_5-assets/"
