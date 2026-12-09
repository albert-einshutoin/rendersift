# P0 feasibility: Servo vs Chromium as the default RenderSift engine

This report contains measurements only. It does not pick between Plan A (Servo default) and Plan B (Chromium default). That decision is the owner's.

## Reproduce

```sh
make p0          # same as ./poc/run.sh
make p0-quick    # smoke run: fewer repetitions, output in /tmp/p0-quick
```

- **Prerequisites:** rustup stable (≥ 1.85), `uv`, Node ≥ 20 with npm, macOS or Linux, and about 5 GB free under `$P0_CACHE` (default `<repo>/.p0-cache`). The heavy cache used here was 2.7 GB for the Servo build, 1.0 GB for cargo sources and 0.6 GB for Playwright Chromium.
- **What it does:**
  1. Builds `poc/servo-render` with `cargo build --release --locked`.
  2. Runs `uv sync --frozen` and `playwright install chromium`.
  3. Runs `npm ci && npm run build` for the React, Vue and Next.js fixtures.
  4. Runs `python -m p0.run`, which benchmarks and then analyses.
- **Outputs:**
  - Raw data: `poc/results/` (`runs.csv`, `cases.csv`, `throughput.csv`, `environment.json`).
  - Generated summary: `summary.md` and `summary.json`.
  - Side-by-side images: `docs/p0-assets/`.
  - Per-run PNGs: under `$P0_CACHE/runs/`. They are not committed.
- **Duration on the machine below:** 967 s wall-clock (about 16 min) for `./poc/run.sh` with the Servo build, Chromium download and `node_modules` already cached. The benchmark itself took 917.6 s.
- **First-run build time was not measured.** A cold `cargo build` compiles all of Servo. Expect it to dominate the first run.

## Environment

| | |
|---|---|
| Machine | Apple M4, 10 cores, 32 GB, macOS 27.0 (26A428) |
| Servo | crate `servo = 0.8.0` (pinned with `=` in `Cargo.toml`, locked in `Cargo.lock`) |
| Servo embedding path | **libservo** embedded in our own binary (`poc/servo-render`), using `SoftwareRenderingContext` (offscreen, no window). It is one process per engine instance, takes JSON jobs on stdin and writes PNGs. The native ready signal is the `WebView::take_screenshot` callback, which waits for load and a stable frame. |
| Chromium | Playwright 1.65.3 (Python), Chromium 159.0.8154.6, `channel="chromium"` (new headless) |
| Toolchain | rustc 1.96.0, Python 3.14.5, Node v24.22.1 |

## Method

**Fixtures.** There are 24 pages, local only, and both engines get byte-identical inputs. Each page is rendered at 2 viewports (1280×800 and 390×844), giving 48 cases. Nothing touches the network. Fonts are bundled OFL files (`poc/fixtures/FONTS.md`), and images are generated from a fixed seed.

| Category | Pages | What they exercise |
|---|---|---|
| static | s01–s06 | typography (hyphenation, ligatures, JP text), tables, forms, image formats incl. AVIF/WebP + a 404, article list, landing page |
| modern-css | m01–m04 | grid/subgrid, flex/gap, sticky + container queries, variable web fonts + custom properties |
| react-vite | r01–r04 | Vite-built React SPA: dashboard, wizard, client router, fetch-then-render |
| vue | v01–v02 | Vite-built Vue SPA: board, settings form |
| nextjs-ssr | n01–n02 | `next start` (Next 16): hydration, streaming SSR with Suspense |
| server-rendered | sr01–sr02 | Jinja templates served by the harness |
| heavy-js | h01–h02 | canvas chart; iframes + CSS/WAAPI animation |
| broken-layout | b01–b02 | overflow, overlap and off-screen content (realistic bugs) |

App pages fetch from a local JSON API with a fixed 150 ms delay. Every page sets `window.__p0Ready = true` when its content is in place. This is the "app-ready marker".

**Captures.** Every render takes two captures:

- **native:** the engine's own load/ready signal. For Servo this is the screenshot callback; for Chromium it is the `load` event.
- **settled:** the marker has been seen, then a further 300 ms has passed.

The timeout is 15 s. Visual comparison uses the settled capture.

**Metrics and runs.**

- **Cold:** 3 runs per case. Each run starts a new engine process, renders, and exits.
  - Servo cold covers spawning `servo-render` through writing the PNG.
  - Chromium cold covers `browser.launch()` through the PNG, measured inside an already-running Playwright driver. Driver start-up is measured separately and reported as a sensitivity check.
- **Warm:** 10 runs per case on one long-lived engine. Each run uses a new WebView for Servo and a new context for Chromium.
- **Peak RSS:** the engine process tree is sampled with psutil every 20 ms. The harness and the Node driver are excluded.
- **Throughput:** all 48 cases at parallelism 1, 4 and 8.
  - Servo uses N pre-started processes.
  - Chromium uses one browser with N concurrent contexts.
- **Diff:** settled Servo PNG vs settled Chromium PNG. A pixel differs if any channel differs by more than 25 out of 255.
  - `diff ratio` is differing pixels divided by total pixels.
  - SSIM is computed on grayscale.
  - `Diff ±1px` is a supplementary measure: a pixel counts as matching if any neighbour within 1 px matches. It is not the threshold metric.
- **Outcome:**
  - `blank`: at least 99.5% of pixels are one colour.
  - `timeout`, `crash`: as named.
  - `js_error`: an uncaught exception or rejected promise.
  - `success`: anything else.
  - `js_error` still counts as rendered for the success threshold, because the criterion is "no blank/crash". Console errors (e.g. the intentional 404 in s04) are recorded separately and do not change the outcome.
- **Determinism:** all 10 warm settled PNGs of a case are pixel-identical.

## Thresholds

| Criterion | Target | Actual | Met |
|---|---|---|---|
| Render success (no blank/crash/timeout) | ≥ 80% of cases | **48/48 = 100%** (Chromium 48/48). 4 of these Servo cases are `js_error` (m04, h02 at both viewports). See also the 3 Servo cold-run crashes below. | **yes** |
| Visual diff ratio ≤ 2% vs Chromium | ≥ 70% of cases | **12/48 = 25%** | **no** |
| Peak memory vs Chromium (median per page, cold) | ≤ 50% | **102.5 MB vs 671.6 MB = 15%** | **yes** |
| Cold start vs Chromium (median) | ≤ 50% | **351 ms vs 392 ms = 89%** | **no** |
| Deterministic output (10 warm runs) | 100% of successful cases | **46/48 = 96%** | **no** |

Sensitivity checks. These do not change any verdict above.

- **Servo cold-run crashes: 3 of 144 cold runs (2.1%)** exited with SIGSEGV (exit −11) before producing a PNG: s01 @1280 (run 0), s05 @390 (run 1) and v02 @1280 (run 0). Each cold run is a fresh `servo-render` process. The case outcome is decided by warm run 0, so these crashes do not appear in the success row above. Every other Servo run succeeded (480/480 warm, 144/144 throughput), and Chromium had 0/144 cold failures. The cause was not investigated.

- **Cold start including the Playwright driver** (median 126 ms) is 351 / 518 ms = **68%**. Still not met.
- **Diff with ±1 px tolerance:** 25/48 = **52%** of cases are ≤ 2%. Still below 70%.
- **Chromium against the same determinism rule:** **44/48**. Both engines fail it on pages with infinite animations.

### Medians across cases

| Metric | Servo | Chromium |
|---|---|---|
| Cold: process start → PNG (ms) | 351 | 392 |
| Warm: native ready → PNG (ms) | 85.8 | 149.7 |
| Warm: marker + 300 ms settle → PNG (ms) | 397 | 502 |
| Peak RSS, cold single page (MB) | 102.5 | 671.6 |
| Peak RSS during a warm render (MB) | 329.7 | 735.7 |

### Throughput (48 renders per level, 0 failures in every row)

| Parallel | Servo pages/min | Chromium pages/min | Servo peak RSS (MB) | Chromium peak RSS (MB) |
|---|---|---|---|---|
| 1 | 81.5 | 94.6 | 230 | 752 |
| 4 | 315.4 | 260.8 | 697 | 1507 |
| 8 | 562.9 | 342.5 | 1193 | ≥ 2440 † |

† During the Chromium ×8 run, the RSS sampler thread stopped on a macOS `sysctl(KERN_PROCARGS2)` permission error raised by a short-lived Chromium helper. The figure is therefore a **lower bound**. The sampler is fixed in this branch (it now skips the unreadable process), but this row was not re-run.

## Per-category breakdown

| Category | Cases | Servo success | Chromium success | Diff ≤ 2% | Median diff | Median diff ±1px | Median SSIM | Servo deterministic | Ready wrong, warm runs (Servo / Chromium) |
|---|---|---|---|---|---|---|---|---|---|
| static | 12 | 12 | 12 | 2 | 0.0508 | 0.0272 | 0.901 | 12 | 0 / 0 |
| modern-css | 8 | 8 | 8 | 0 | 0.0529 | 0.0373 | 0.911 | 8 | 0 / 0 |
| react-vite | 8 | 8 | 8 | 4 | 0.0175 | 0.0082 | 0.970 | 8 | 60 / 59 |
| vue | 4 | 4 | 4 | 2 | 0.0243 | 0.0103 | 0.961 | 4 | 40 / 40 |
| nextjs-ssr | 4 | 4 | 4 | 1 | 0.0300 | 0.0138 | 0.957 | 4 | 20 / 20 |
| server-rendered | 4 | 4 | 4 | 0 | 0.0417 | 0.0185 | 0.936 | 4 | 0 / 0 |
| heavy-js | 4 | 4 | 4 | 1 | 0.0388 | 0.0246 | 0.903 | 2 | 40 / 40 |
| broken-layout | 4 | 4 | 4 | 2 | 0.0244 | 0.0135 | 0.960 | 4 | 0 / 0 |

The full per-case table is in [`poc/results/summary.md`](../poc/results/summary.md).

## Ready detection

| Engine | Warm runs | Native capture ≠ settled capture | Marker never seen | Marker not yet set at native capture |
|---|---|---|---|---|
| Servo | 480 | 160 | 0 | 180 |
| Chromium | 480 | 159 | 0 | 186 |

Neither engine's native signal (Servo's screenshot readiness, Chromium's `load`) is enough on pages that fetch data after load: the react-vite, vue, nextjs-ssr and heavy-js pages. Both engines need an app-level readiness rule, and they need it equally. This is not a differentiator between them.

## Determinism

- **h02, iframes + infinite animations:**
  - Servo produced 10 distinct outputs in 10 runs (max diff 0.6%).
  - Chromium produced 5 (max diff 0.86%).
  - Both are expected for a page that never stops animating.
- **v01:** Chromium produced 2–3 distinct outputs, all below the diff tolerance (max diff 0.0). Servo was stable.
- **A one-off Servo font-face race, not reproduced in the full runs:** in an early smoke run, run 0 of s01 rendered before the italic face was applied. Treat it as a known risk, not a measured rate.

## Failures

Fail here means diff > 2% or outcome ≠ success. The images in each linked file are, left to right: Servo, Chromium, and a diff mask (red pixels differ by more than 25).

| Case | Diff | Diff ±1px | SSIM | Servo outcome | Image |
|---|---|---|---|---|---|
| b01 @1280 | 0.033 | 0.021 | 0.94 | success | [b01-overflow_1280x800](p0-assets/b01-overflow_1280x800.jpg) |
| b01 @390 | 0.035 | 0.019 | 0.94 | success | [b01-overflow_390x844](p0-assets/b01-overflow_390x844.jpg) |
| h01 @390 | 0.020 | 0.009 | 0.97 | success | [h01-canvas-chart_390x844](p0-assets/h01-canvas-chart_390x844.jpg) |
| h02 @1280 | 0.057 | 0.040 | 0.83 | js_error | [h02-iframes-animation_1280x800](p0-assets/h02-iframes-animation_1280x800.jpg) |
| h02 @390 | 0.085 | 0.061 | 0.78 | js_error | [h02-iframes-animation_390x844](p0-assets/h02-iframes-animation_390x844.jpg) |
| m01 @1280 | 0.029 | 0.021 | 0.93 | success | [m01-grid_1280x800](p0-assets/m01-grid_1280x800.jpg) |
| m01 @390 | 0.107 | 0.092 | 0.75 | success | [m01-grid_390x844](p0-assets/m01-grid_390x844.jpg) |
| m02 @1280 | 0.033 | 0.019 | 0.94 | success | [m02-flex_1280x800](p0-assets/m02-flex_1280x800.jpg) |
| m02 @390 | 0.069 | 0.058 | 0.91 | success | [m02-flex_390x844](p0-assets/m02-flex_390x844.jpg) |
| m03 @1280 | 0.045 | 0.032 | 0.92 | success | [m03-sticky-responsive_1280x800](p0-assets/m03-sticky-responsive_1280x800.jpg) |
| m03 @390 | 0.084 | 0.059 | 0.84 | success | [m03-sticky-responsive_390x844](p0-assets/m03-sticky-responsive_390x844.jpg) |
| m04 @1280 | 0.043 | 0.022 | 0.91 | js_error | [m04-webfonts-vars_1280x800](p0-assets/m04-webfonts-vars_1280x800.jpg) |
| m04 @390 | 0.061 | 0.043 | 0.88 | js_error | [m04-webfonts-vars_390x844](p0-assets/m04-webfonts-vars_390x844.jpg) |
| n01 @390 | 0.035 | 0.015 | 0.95 | success | [n01-hydration_390x844](p0-assets/n01-hydration_390x844.jpg) |
| n02 @1280 | 0.025 | 0.012 | 0.96 | success | [n02-streaming_1280x800](p0-assets/n02-streaming_1280x800.jpg) |
| n02 @390 | 0.075 | 0.034 | 0.88 | success | [n02-streaming_390x844](p0-assets/n02-streaming_390x844.jpg) |
| r01 @390 | 0.028 | 0.015 | 0.96 | success | [r01-dashboard_390x844](p0-assets/r01-dashboard_390x844.jpg) |
| r02 @1280 | 0.022 | 0.016 | 0.95 | success | [r02-wizard_1280x800](p0-assets/r02-wizard_1280x800.jpg) |
| r02 @390 | 0.059 | 0.039 | 0.87 | success | [r02-wizard_390x844](p0-assets/r02-wizard_390x844.jpg) |
| r03 @390 | 0.026 | 0.009 | 0.96 | success | [r03-router_390x844](p0-assets/r03-router_390x844.jpg) |
| s01 @1280 | 0.073 | 0.056 | 0.83 | success | [s01-typography_1280x800](p0-assets/s01-typography_1280x800.jpg) |
| s01 @390 | 0.201 | 0.167 | 0.55 | success | [s01-typography_390x844](p0-assets/s01-typography_390x844.jpg) |
| s02 @1280 | 0.060 | 0.044 | 0.83 | success | [s02-tables_1280x800](p0-assets/s02-tables_1280x800.jpg) |
| s02 @390 | 0.107 | 0.079 | 0.72 | success | [s02-tables_390x844](p0-assets/s02-tables_390x844.jpg) |
| s03 @1280 | 0.034 | 0.032 | 0.88 | success | [s03-forms_1280x800](p0-assets/s03-forms_1280x800.jpg) |
| s03 @390 | 0.071 | 0.062 | 0.76 | success | [s03-forms_390x844](p0-assets/s03-forms_390x844.jpg) |
| s05 @1280 | 0.022 | 0.009 | 0.97 | success | [s05-article-list_1280x800](p0-assets/s05-article-list_1280x800.jpg) |
| s05 @390 | 0.054 | 0.022 | 0.92 | success | [s05-article-list_390x844](p0-assets/s05-article-list_390x844.jpg) |
| s06 @1280 | 0.026 | 0.013 | 0.96 | success | [s06-landing_1280x800](p0-assets/s06-landing_1280x800.jpg) |
| s06 @390 | 0.048 | 0.023 | 0.93 | success | [s06-landing_390x844](p0-assets/s06-landing_390x844.jpg) |
| sr01 @1280 | 0.033 | 0.012 | 0.95 | success | [sr01-orders_1280x800](p0-assets/sr01-orders_1280x800.jpg) |
| sr01 @390 | 0.050 | 0.022 | 0.93 | success | [sr01-orders_390x844](p0-assets/sr01-orders_390x844.jpg) |
| sr02 @1280 | 0.030 | 0.015 | 0.96 | success | [sr02-post_1280x800](p0-assets/sr02-post_1280x800.jpg) |
| sr02 @390 | 0.076 | 0.041 | 0.92 | success | [sr02-post_390x844](p0-assets/sr02-post_390x844.jpg) |
| v01 @390 | 0.032 | 0.013 | 0.96 | success | [v01-board_390x844](p0-assets/v01-board_390x844.jpg) |
| v02 @390 | 0.104 | 0.086 | 0.77 | success | [v02-settings_390x844](p0-assets/v02-settings_390x844.jpg) |

Images for the cases that pass are in the same folder.

### Observed causes, read from the images

- **Missing features** that change layout or content:
  - `hyphens: auto` is not applied, which reflows the whole s01 article.
  - Variable-font `wght` / `font-variation-settings` are not applied (m04).
  - The `FontFace` API is missing (m04 js_error).
  - `Element.animate` is missing (h02 js_error).
  - `accent-color` is not applied, and native checkbox, radio, select and date controls look different (s03, v02).
- **Small metric differences that add up:** grid, flex and table track sizes and row heights differ by a few px. Each row shifts the next, so whole lower sections end up misaligned (m01, s02, s03, n02). This is why `Diff ±1px` helps only partly.
- **Text rasterisation:** glyph anti-aliasing and font weight rendering differ slightly. The effect shows up everywhere there is dense text.
- **Viewport:** 390 px is worse than 1280 px in every category (more wrapping, so more accumulated shift).

## Options (not a recommendation)

1. **Continue Plan A: Servo as the default engine.**
   - Accept, or work to close, the visual-parity gap (25% of cases within 2% vs the 70% target).
   - Accept that cold start is not a differentiator (89%, or 67% including the driver).
   - The strengths measured here are memory (15% of Chromium cold, 45% warm) and parallel throughput (1.6× at ×8). Against that: 3/144 Servo cold runs crashed, and Chromium had no crashes.
2. **Plan A with a narrower scope.** Servo is the default only for categories where it is closest to Chromium:
   - react-vite: 4/8 within 2%, median 1.75%
   - vue: 2/4 within 2%, median 2.4%
   - broken-layout: 2/4 within 2%, median 2.4%

   Chromium would be used for static/editorial typography, modern-css, server-rendered tables and forms, and heavy-js. No category meets the 70% diff bar on its own, so the scope would also need a looser diff target or per-category baselines.
3. **Plan B: Chromium as the default engine.** Servo stays an optional or experimental backend. The trade-off is roughly 4–6× more memory per page and lower throughput at high parallelism.

## Not measured, and why

- **First (cold-cache) Servo build time.** Every timed run reused the build cache. The duration above is for cached builds only.
- **Linux, CI hardware and containers.** Only one macOS/arm64 machine was used. Diff numbers depend on font rasterisation per OS.
- **Chromium `headless-shell`.** It hung on this machine during setup. Only `channel="chromium"` (new headless) was measured.
- **Servo multiprocess / sandbox mode.** Only libservo's default single-process embedding was measured.
- **Full-page (scrolling) screenshots, very long pages, and user interaction** (clicks, form input). Captures are viewport-sized only.
- **Network and third-party resources** (CDNs, ads, analytics). All fixtures are local by design.
- **Viewports other than 1280×800 and 390×844, and device scale factors other than 1.**
- **GPU rendering.** Servo used `SoftwareRenderingContext`. Chromium used its default headless path.

## Known gaps in this data

- The Chromium ×8 peak RSS is a lower bound (see †).
- **b01 was re-rendered after the main run.** Its API-key text was changed to an obviously fake placeholder (`EXAMPLE_NOT_A_REAL_KEY_000…`, same length, so the box still overflows), so that secret scanners don't flag it. Only b01's cold and warm runs were redone, on both engines (run `20261209-123427`, merged into `poc/results/runs.csv` and the canonical run dir). b01 diff moved from 0.0323 to 0.0327 at 1280 and from 0.0348 to 0.0354 at 390. Both still fail the 2% bar, so no verdict changed. The throughput rows still include the original b01 render (1 of 48 pages per level).
- Paths in `runs.csv` are relative to the run dir, and `environment.json` records `run_id` and `$P0_CACHE`-relative paths. The committed files from the main run were rewritten to this format: a path-only rewrite with no change to any measurement. `python -m p0.analyze` finds PNGs under `$P0_CACHE/runs/<run_id>` (override with `P0_RUN_DIR`).
- The cold-start threshold row excludes Playwright driver start-up. The sensitivity line includes it.
- The diff threshold uses Chromium as ground truth. Where both engines are "acceptable" but different (form controls, anti-aliasing), the threshold counts it against Servo.
- The fixture set is 24 pages. Category-level numbers come from 4–12 cases each and are indicative, not statistically strong.
- `js_error` counts as rendered for the success threshold. If it counted as a failure, Servo success would be 44/48 = 92%, which is still met.
