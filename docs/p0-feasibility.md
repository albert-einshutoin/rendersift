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
  - Per-run PNGs: under `$RENDERSIFT_WORK_DIR/runs/` (unset: the system temp dir; never the repo tree, see [p0_7-crash-retry.md](p0_7-crash-retry.md)). They are not committed.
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

**Captures.** Every warm render takes two captures:

- **native:** the PNG taken at the engine's own ready signal. For Servo this is the `WebView::take_screenshot` callback, which waits for the load event, render-blocking resources, images, web fonts and a stable frame. For Chromium it is `page.goto(wait_until="load")` followed by `page.screenshot`.
- **settled:** the app-ready marker has been seen, then a further 300 ms has passed.

Cold runs take the native capture only. The timeout is 15 s. Visual comparison between engines uses the settled capture of warm run 0.

**Metrics and runs.**

- **Cold:** 3 runs per case. Each run starts a new engine process and renders one page.
  - The timer starts just before the engine process is spawned (Servo) or `browser.launch()` is called (Chromium). It stops when the **native PNG has been written**. Both endpoints are taken on the harness's own Python wall clock: for Chromium when `page.screenshot` returns, for Servo when the harness receives the `png_written` line that `servo-render` prints to stdout right after the PNG is saved.
  - Work after the PNG is not in the cold time: the marker and page-error probes, Servo's fixed 200 ms WebView teardown, and Chromium's context close. It is recorded separately as `t_cold_total_ms` (engine start → engine call returned) and shown as a sensitivity check.
  - Chromium cold is measured inside an already-running Playwright driver. Driver start-up is measured separately and shown as a sensitivity check.
- **Warm:** 10 runs per case on one long-lived engine. Each run uses a new WebView for Servo and a new context for Chromium.
- **Peak RSS:** the engine process tree is sampled with psutil every 20 ms. The harness and the Node driver are excluded. Reported in MiB.
- **Throughput:** all 48 cases at parallelism 1, 4 and 8.
  - Servo uses N pre-started processes.
  - Chromium uses one browser with N concurrent contexts.
- **Diff:** settled Servo PNG vs settled Chromium PNG. A pixel differs if any RGB channel differs by more than 25 out of 255. If the two images differ in size, the non-overlapping area counts as differing.
  - `diff ratio` is differing pixels divided by total pixels.
  - SSIM is computed on grayscale.
  - `Diff ±1px` is a supplementary measure, not the threshold metric. It is computed in both directions. A Servo pixel mismatches if no Chromium pixel within 1 px is within tolerance, and the same is checked for each Chromium pixel against Servo. A pixel counts as differing if it mismatches in **either** direction (the union of both mismatch masks), plus any size-mismatch area.
- **Outcome** (from warm run 0):
  - `blank`: at least 99.5% of pixels are one colour while the other engine rendered content.
  - `timeout`, `crash`: as named.
  - `js_error`: an uncaught exception or rejected promise.
  - `success`: anything else.
  - **The success threshold counts `js_error` as success**, because the criterion is "no blank/crash". The threshold row also shows the count without `js_error` and the per-run cold success. Console errors (e.g. the intentional 404 in s04) are recorded separately and do not change the outcome.
- **Determinism:** a case is deterministic only if **all** 10 warm runs completed, and their settled PNGs have one decoded-pixel hash and one PNG file hash. A case with any failed or missing warm run counts as not deterministic.

## Thresholds

Everything between the `p0:` markers in this report is generated from `poc/results/` by `python -m p0.analyze`, or from the committed result files alone by `python -m report_sync --write` (run in `poc/harness`; CI runs it as a check). Do not edit it by hand.

<!-- p0:thresholds -->
| Criterion | Target | Actual | Met |
|---|---|---|---|
| Render success (no blank/crash/timeout) | >= 80% of cases | 48/48 = 100.0% (Chromium 48/48). Counts `js_error` as success; excluding it: Servo 44/48, Chromium 48/48. Cold runs that produced a PNG: Servo 144/144, Chromium 144/144 | **yes** |
| Visual diff ratio <= 2% vs Chromium | >= 70% of cases | 12/48 = 25.0% | **no** |
| Peak memory vs Chromium (median per-page, cold) | <= 50% | 103.25 MiB vs 672.0 MiB = 15% | **yes** |
| Cold start vs Chromium (median, engine start -> native PNG written) | <= 50% | 139 ms vs 387 ms = 36% | **yes** |
| Deterministic output (all 10 warm runs completed, identical pixels and PNG bytes) | 100% of successful cases | 46/48 (Chromium 44/48) | **no** |

Sensitivity checks (none of these is a threshold metric):

- **Cold start including the Playwright driver** (median 128 ms, added to Chromium only): Servo/Chromium = 26.92%.
- **Cold start until the engine call returned** (`t_cold_total_ms`: adds the post-PNG page probes, Servo's fixed 200 ms WebView teardown and Chromium's context close): 346 ms vs 393 ms = 88.12%.
- **Diff with ±1 px tolerance:** 25/48 cases are <= 2%.

Cold runs that failed (3 per case, each a fresh engine process; the case outcome above comes from warm run 0, so these are not in the success row):

- **servo:** 0/144
- **chromium:** 0/144
<!-- /p0:thresholds -->

From P0.6 on, the determinism criterion is **deterministic within tolerance (max 7/255 channel drift, findings identical)** (owner decision after P0.5; see [p0_5-bug-detection.md](p0_5-bug-detection.md)). The P0 row above keeps its own exact-pixel rule and number.

### Key ratios

<!-- p0:key-ratios -->
- Visual parity: 12/48 = 25.00% of cases within 2% (target 70%); 25/48 with ±1 px tolerance.
- Cold start, Servo/Chromium: 35.82% to native PNG; 26.92% with the Playwright driver added to Chromium; 88.12% until the engine call returned.
- Memory, Servo/Chromium: 15.36% cold, 43.33% warm (Chromium uses 6.51× cold and 2.31× warm).
- Throughput at ×8, Servo/Chromium: 1.64×.
- Cold-run failures: Servo 0/144, Chromium 0/144.
<!-- /p0:key-ratios -->

### Medians across cases

<!-- p0:medians -->
| Metric (median across cases) | Servo | Chromium |
|---|---|---|
| Cold: engine start → native PNG written (ms) | 139 | 387 |
| Cold: engine start → engine call returned (ms, median over runs) | 346 | 393 |
| Warm: native ready → PNG (ms) | 85.45 | 149.70 |
| Warm: marker + 300 ms settle → PNG (ms) | 397 | 502 |
| Peak RSS, cold single page (MiB) | 103.25 | 672.00 |
| Peak RSS during a warm render (MiB) | 317.75 | 733.25 |
<!-- /p0:medians -->

### Throughput (48 renders per level)

<!-- p0:throughput -->
| Engine | Parallel | Renders | Failures | Wall (s) | Pages/min | Peak RSS (MiB) |
|---|---|---|---|---|---|---|
| servo | 1 | 48 | 0 | 35.32 | 81.5 | 230 |
| servo | 4 | 48 | 0 | 9.13 | 315.4 | 697 |
| servo | 8 | 48 | 0 | 5.12 | 562.9 | 1193 |
| chromium | 1 | 48 | 0 | 30.44 | 94.6 | 752 |
| chromium | 4 | 48 | 0 | 11.04 | 260.8 | 1507 |
| chromium | 8 | 48 | 0 | 8.41 | 342.5 | ≥ 2440 † |

† Lower bound. During the Chromium ×8 run the RSS sampler thread stopped on a macOS sysctl(KERN_PROCARGS2) permission error raised by a short-lived Chromium helper, so later samples are missing. The sampler now skips unreadable processes, but this row was not re-run.
<!-- /p0:throughput -->

## Per-category breakdown

<!-- p0:categories -->
| Category | Cases | Servo success | Chromium success | Diff ≤ 2% | Median diff | Median diff ±1px | Median SSIM | Deterministic (Servo / Chromium) | Ready wrong, warm runs (Servo / Chromium) |
|---|---|---|---|---|---|---|---|---|---|
| broken-layout | 4 | 4 | 4 | 2 | 0.0244 | 0.0135 | 0.960 | 4 / 4 | 0 / 0 |
| heavy-js | 4 | 4 | 4 | 1 | 0.0388 | 0.0246 | 0.903 | 2 / 2 | 40 / 40 |
| modern-css | 8 | 8 | 8 | 0 | 0.0529 | 0.0373 | 0.911 | 8 / 8 | 0 / 0 |
| nextjs-ssr | 4 | 4 | 4 | 1 | 0.0300 | 0.0138 | 0.957 | 4 / 4 | 20 / 20 |
| react-vite | 8 | 8 | 8 | 4 | 0.0175 | 0.0082 | 0.970 | 8 / 8 | 60 / 59 |
| static | 12 | 12 | 12 | 2 | 0.0508 | 0.0272 | 0.901 | 12 / 12 | 0 / 0 |
| server-rendered | 4 | 4 | 4 | 0 | 0.0417 | 0.0185 | 0.936 | 4 / 4 | 0 / 0 |
| vue | 4 | 4 | 4 | 2 | 0.0243 | 0.0103 | 0.961 | 4 / 2 | 40 / 40 |
<!-- /p0:categories -->

The full per-case table is in [`poc/results/summary.md`](../poc/results/summary.md).

## Ready detection

<!-- p0:ready -->
| Engine | Successful warm runs | Native ≠ settled, or marker missing | Marker never seen | Marker not yet set at native capture |
|---|---|---|---|---|
| servo | 480 | 160 | 0 | 180 |
| chromium | 480 | 159 | 0 | 189 |

“Native ≠ settled” means: in that run, at least one pixel of the native capture differs from the settled capture by more than 25/255 in some RGB channel, or the app-ready marker was never seen.
<!-- /p0:ready -->

Neither engine's native signal (Servo's screenshot readiness, Chromium's `load`) is enough on pages that fetch data after load: the react-vite, vue, nextjs-ssr and heavy-js pages. Both engines need an app-level readiness rule, and they need it equally. This is not a differentiator between them.

## Determinism

<!-- p0:determinism -->
Rule: a case is deterministic only if all 10 warm runs completed and their settled PNGs share one decoded-pixel hash and one file hash. Successful cases that pass: Servo 46/48, Chromium 44/48.

- **servo** not deterministic: h02 @1280: 10/10 runs ok, 10 distinct outputs (9 after run 0), max diff 0.60%; h02 @390: 10/10 runs ok, 10 distinct outputs (9 after run 0), max diff 0.61%.
- **chromium** not deterministic: h02 @1280: 10/10 runs ok, 5 distinct outputs (5 after run 0), max diff 0.86%; h02 @390: 10/10 runs ok, 5 distinct outputs (4 after run 0), max diff 0.87%; v01 @1280: 10/10 runs ok, 3 distinct outputs (3 after run 0), max diff 0.00%; v01 @390: 10/10 runs ok, 2 distinct outputs (2 after run 0), max diff 0.00%.
<!-- /p0:determinism -->

- h02 (iframes + infinite animations) never stops animating, so distinct outputs are expected on both engines.
- In v01, Chromium's distinct outputs differ only below the 25/255 channel tolerance. They still fail the rule, because it requires identical pixels.
- **A one-off Servo font-face race, not reproduced in the full runs:** in an early smoke run, run 0 of s01 rendered before the italic face was applied. Treat it as a known risk, not a measured rate.

## Failures

This table covers the **warm comparison only**: the settled capture of warm run 0 on each engine. A case is listed if its diff is > 2% or its Servo outcome is not `success`/`js_error`. Cold-run crashes are separate processes that produce no comparison image; they are listed under Thresholds. The images in each linked file are, left to right: Servo, Chromium, and a diff mask (red pixels differ by more than 25/255 in some channel).

<!-- p0:failures -->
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
<!-- /p0:failures -->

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

The numbers behind these options are in [Key ratios](#key-ratios) and the [per-category table](#per-category-breakdown).

1. **Continue Plan A: Servo as the default engine.**
   - Accept, or work to close, the visual-parity gap. It is the one threshold far from its target.
   - Cold start to the native PNG meets the target. If the engine's own post-PNG teardown is counted, it does not (see the `t_cold_total_ms` sensitivity line).
   - The strengths measured here are memory (cold and warm) and parallel throughput at ×8. Against that: Servo had intermittent cold-run crashes (SIGSEGV) in fresh processes in the earlier cold measurements (3/144, then 1/144; 0/144 in the current one, see [Known gaps](#known-gaps-in-this-data)), and Chromium had none in any of them.
   - Determinism fails on both engines, only on pages that never stop animating (h02) or that differ below tolerance (v01, Chromium).
2. **Plan A with a narrower scope.** Servo is the default only for the categories where it is closest to Chromium: react-vite, vue and broken-layout have the lowest median diffs and the most cases within 2%. Chromium would be used for static/editorial typography, modern-css, server-rendered tables and forms, and heavy-js. No category meets the 70% diff bar on its own, so the scope would also need a looser diff target or per-category baselines.
3. **Plan B: Chromium as the default engine.** Servo stays an optional or experimental backend. The trade-off is the memory multiple and the ×8 throughput gap in [Key ratios](#key-ratios).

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
- **The cold phase was measured three times; only the last one is in `runs.csv`.** Earlier rows are kept in `poc/results/superseded/` and summarised below (generated from those files).
  - `cold-v1-stop-after-teardown`: the main run. The timer stopped only after post-PNG work, which added about 200 ms to Servo (its fixed WebView teardown plus probes) and a few ms to Chromium (context close).
  - `cold-v2-servo-synthesized-endpoint`: both engines re-run (run `20261209-131414`, 131 s) with the timer stopped at the written PNG. Servo's endpoint was synthesized (job send time + the time `servo-render` reported), while Chromium's was the harness wall clock. Chromium's cold rows, its PNGs and `playwright_driver_start_ms` still come from this run.
  - `current`: Servo only re-run (run `20261209-134853`) with the `png_written` wall-clock endpoint described in Method. Warm and throughput rows are unchanged throughout.
  - "(current)" marks an engine that was not re-measured in that version.

<!-- p0:cold-history -->
| Version | Servo cold median | Chromium cold median | Servo/Chromium | Servo cold failures | Chromium cold failures |
|---|---|---|---|---|---|
| `cold-v1-stop-after-teardown` | 350.90 ms | 392.15 ms | 89.48% | 3/144 | 0/144 |
| `cold-v2-servo-synthesized-endpoint` | 138.85 ms | 387.40 ms (current) | 35.84% | 1/144 | 0/144 |
| `current` | 138.75 ms | 387.40 ms | 35.82% | 0/144 | 0/144 |
<!-- /p0:cold-history -->

  The failed Servo cold runs differ between versions (v1: s01 @1280, s05 @390, v02 @1280) and cold peak RSS moved by under 1%, which points to intermittent crashes rather than specific pages.
- **b01 was re-rendered after the main run.** Its API-key text was changed to an obviously fake placeholder (`EXAMPLE_NOT_A_REAL_KEY_000…`, same length, so the box still overflows), so that secret scanners don't flag it. b01's warm runs come from run `20261209-123427`. Its diff moved from 0.0323 to 0.0327 at 1280 and from 0.0348 to 0.0354 at 390, still above 2%. The throughput rows still include the original b01 render (1 of 48 pages per level).
- Paths in `runs.csv` are relative to the run dir, and `environment.json` records `run_id` and `$P0_CACHE`-relative paths. `python -m p0.analyze` finds PNGs in the `work_dir` recorded in `environment.json` (the committed run: `$P0_CACHE/runs/<run_id>`, from before P0.7; new runs: `$RENDERSIFT_WORK_DIR/runs/<run_id>`, or the system temp dir when it is unset). A run written with `P0_WORK_DIR` outside those roots records `<outside repo>/<run_id>`, and the analysis looks under `<P0_WORK_DIR>/<run_id>`, so re-analyse with the same `P0_WORK_DIR`. Override with `P0_RUN_DIR`. It regenerates `poc/results/summary.*`, `cases.csv`, `docs/p0-assets/` and the generated blocks of this report.
- The diff threshold uses Chromium as ground truth. Where both engines are "acceptable" but different (form controls, anti-aliasing), the threshold counts it against Servo.
- The fixture set is 24 pages. Category-level numbers come from 4–12 cases each and are indicative, not statistically strong.
