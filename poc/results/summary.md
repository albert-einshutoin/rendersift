# P0 results summary (generated)

## Thresholds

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

## Key ratios

- Visual parity: 12/48 = 25.00% of cases within 2% (target 70%); 25/48 with ±1 px tolerance.
- Cold start, Servo/Chromium: 35.82% to native PNG; 26.92% with the Playwright driver added to Chromium; 88.12% until the engine call returned.
- Memory, Servo/Chromium: 15.36% cold, 43.33% warm (Chromium uses 6.51× cold and 2.31× warm).
- Throughput at ×8, Servo/Chromium: 1.64×.
- Cold-run failures: Servo 0/144, Chromium 0/144.

## Medians across cases

| Metric (median across cases) | Servo | Chromium |
|---|---|---|
| Cold: engine start → native PNG written (ms) | 139 | 387 |
| Cold: engine start → engine call returned (ms, median over runs) | 346 | 393 |
| Warm: native ready → PNG (ms) | 85.45 | 149.70 |
| Warm: marker + 300 ms settle → PNG (ms) | 397 | 502 |
| Peak RSS, cold single page (MiB) | 103.25 | 672.00 |
| Peak RSS during a warm render (MiB) | 317.75 | 733.25 |

## Cold-start history (superseded measurements)

| Version | Servo cold median | Chromium cold median | Servo/Chromium | Servo cold failures | Chromium cold failures |
|---|---|---|---|---|---|
| `cold-v1-stop-after-teardown` | 350.90 ms | 392.15 ms | 89.48% | 3/144 | 0/144 |
| `cold-v2-servo-synthesized-endpoint` | 138.85 ms | 387.40 ms (current) | 35.84% | 1/144 | 0/144 |
| `current` | 138.75 ms | 387.40 ms | 35.82% | 0/144 | 0/144 |

## Per category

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

## Throughput

| Engine | Parallel | Renders | Failures | Wall (s) | Pages/min | Peak RSS (MiB) |
|---|---|---|---|---|---|---|
| servo | 1 | 48 | 0 | 35.32 | 81.5 | 230 |
| servo | 4 | 48 | 0 | 9.13 | 315.4 | 697 |
| servo | 8 | 48 | 0 | 5.12 | 562.9 | 1193 |
| chromium | 1 | 48 | 0 | 30.44 | 94.6 | 752 |
| chromium | 4 | 48 | 0 | 11.04 | 260.8 | 1507 |
| chromium | 8 | 48 | 0 | 8.41 | 342.5 | ≥ 2440 † |

† Lower bound. During the Chromium ×8 run the RSS sampler thread stopped on a macOS sysctl(KERN_PROCARGS2) permission error raised by a short-lived Chromium helper, so later samples are missing. The sampler now skips unreadable processes, but this row was not re-run.

## Ready detection

| Engine | Successful warm runs | Native ≠ settled, or marker missing | Marker never seen | Marker not yet set at native capture |
|---|---|---|---|---|
| servo | 480 | 160 | 0 | 180 |
| chromium | 480 | 159 | 0 | 189 |

“Native ≠ settled” means: in that run, at least one pixel of the native capture differs from the settled capture by more than 25/255 in some RGB channel, or the app-ready marker was never seen.

## Determinism

Rule: a case is deterministic only if all 10 warm runs completed and their settled PNGs share one decoded-pixel hash and one file hash. Successful cases that pass: Servo 46/48, Chromium 44/48.

- **servo** not deterministic: h02 @1280: 10/10 runs ok, 10 distinct outputs (9 after run 0), max diff 0.60%; h02 @390: 10/10 runs ok, 10 distinct outputs (9 after run 0), max diff 0.61%.
- **chromium** not deterministic: h02 @1280: 10/10 runs ok, 5 distinct outputs (5 after run 0), max diff 0.86%; h02 @390: 10/10 runs ok, 5 distinct outputs (4 after run 0), max diff 0.87%; v01 @1280: 10/10 runs ok, 3 distinct outputs (3 after run 0), max diff 0.00%; v01 @390: 10/10 runs ok, 2 distinct outputs (2 after run 0), max diff 0.00%.

## Per case

| Case | Servo | Chromium | Diff | Diff ±1px | SSIM | Servo det. | Chromium det. | Servo cold ms | Chromium cold ms | Servo RSS MiB | Chromium RSS MiB | Image |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| b01-overflow@1280x800 | success | success | 0.0327 | 0.0211 | 0.940 | True | True | 127 | 364 | 103.5 | 658.5 | [img](../../docs/p0-assets/b01-overflow_1280x800.jpg) |
| b01-overflow@390x844 | success | success | 0.0353 | 0.0195 | 0.940 | True | True | 142 | 388 | 96.3 | 660.5 | [img](../../docs/p0-assets/b01-overflow_390x844.jpg) |
| b02-overlap-offscreen@1280x800 | success | success | 0.0053 | 0.0023 | 0.992 | True | True | 140 | 358 | 100.0 | 667.7 | [img](../../docs/p0-assets/b02-overlap-offscreen_1280x800.jpg) |
| b02-overlap-offscreen@390x844 | success | success | 0.0162 | 0.0076 | 0.980 | True | True | 122 | 353 | 92.7 | 660.6 | [img](../../docs/p0-assets/b02-overlap-offscreen_390x844.jpg) |
| h01-canvas-chart@1280x800 | success | success | 0.0075 | 0.0036 | 0.991 | True | True | 110 | 387 | 117.5 | 674.6 | [img](../../docs/p0-assets/h01-canvas-chart_1280x800.jpg) |
| h01-canvas-chart@390x844 | success | success | 0.0204 | 0.0095 | 0.973 | True | True | 113 | 352 | 100.2 | 668.3 | [img](../../docs/p0-assets/h01-canvas-chart_390x844.jpg) |
| h02-iframes-animation@1280x800 | js_error | success | 0.0573 | 0.0398 | 0.833 | False | False | 136 | 416 | 126.4 | 694.6 | [img](../../docs/p0-assets/h02-iframes-animation_1280x800.jpg) |
| h02-iframes-animation@390x844 | js_error | success | 0.0852 | 0.0614 | 0.776 | False | False | 139 | 393 | 124.5 | 687.5 | [img](../../docs/p0-assets/h02-iframes-animation_390x844.jpg) |
| m01-grid@1280x800 | success | success | 0.0287 | 0.0213 | 0.926 | True | True | 155 | 376 | 109.6 | 680.4 | [img](../../docs/p0-assets/m01-grid_1280x800.jpg) |
| m01-grid@390x844 | success | success | 0.1066 | 0.0916 | 0.750 | True | True | 150 | 380 | 100.8 | 672.7 | [img](../../docs/p0-assets/m01-grid_390x844.jpg) |
| m02-flex@1280x800 | success | success | 0.0332 | 0.0194 | 0.940 | True | True | 142 | 388 | 111.7 | 672.3 | [img](../../docs/p0-assets/m02-flex_1280x800.jpg) |
| m02-flex@390x844 | success | success | 0.0693 | 0.0580 | 0.913 | True | True | 143 | 402 | 97.4 | 662.7 | [img](../../docs/p0-assets/m02-flex_390x844.jpg) |
| m03-sticky-responsive@1280x800 | success | success | 0.0451 | 0.0317 | 0.919 | True | True | 116 | 385 | 112.4 | 682.0 | [img](../../docs/p0-assets/m03-sticky-responsive_1280x800.jpg) |
| m03-sticky-responsive@390x844 | success | success | 0.0843 | 0.0594 | 0.839 | True | True | 116 | 438 | 105.1 | 677.3 | [img](../../docs/p0-assets/m03-sticky-responsive_390x844.jpg) |
| m04-webfonts-vars@1280x800 | js_error | success | 0.0430 | 0.0222 | 0.910 | True | True | 115 | 456 | 115.0 | 676.1 | [img](../../docs/p0-assets/m04-webfonts-vars_1280x800.jpg) |
| m04-webfonts-vars@390x844 | js_error | success | 0.0607 | 0.0429 | 0.885 | True | True | 116 | 465 | 100.9 | 681.6 | [img](../../docs/p0-assets/m04-webfonts-vars_390x844.jpg) |
| n01-hydration@1280x800 | success | success | 0.0108 | 0.0050 | 0.986 | True | True | 137 | 415 | 111.6 | 676.9 | [img](../../docs/p0-assets/n01-hydration_1280x800.jpg) |
| n01-hydration@390x844 | success | success | 0.0351 | 0.0153 | 0.951 | True | True | 135 | 363 | 106.4 | 670.8 | [img](../../docs/p0-assets/n01-hydration_390x844.jpg) |
| n02-streaming@1280x800 | success | success | 0.0249 | 0.0124 | 0.964 | True | True | 270 | 492 | 106.7 | 670.8 | [img](../../docs/p0-assets/n02-streaming_1280x800.jpg) |
| n02-streaming@390x844 | success | success | 0.0748 | 0.0340 | 0.878 | True | True | 262 | 484 | 100.3 | 663.2 | [img](../../docs/p0-assets/n02-streaming_390x844.jpg) |
| r01-dashboard@1280x800 | success | success | 0.0133 | 0.0074 | 0.979 | True | True | 130 | 394 | 97.8 | 660.4 | [img](../../docs/p0-assets/r01-dashboard_1280x800.jpg) |
| r01-dashboard@390x844 | success | success | 0.0280 | 0.0152 | 0.956 | True | True | 133 | 401 | 90.7 | 662.2 | [img](../../docs/p0-assets/r01-dashboard_390x844.jpg) |
| r02-wizard@1280x800 | success | success | 0.0216 | 0.0156 | 0.952 | True | True | 135 | 380 | 109.5 | 677.1 | [img](../../docs/p0-assets/r02-wizard_1280x800.jpg) |
| r02-wizard@390x844 | success | success | 0.0593 | 0.0387 | 0.865 | True | True | 138 | 394 | 101.7 | 671.0 | [img](../../docs/p0-assets/r02-wizard_390x844.jpg) |
| r03-router@1280x800 | success | success | 0.0083 | 0.0033 | 0.987 | True | True | 135 | 351 | 101.2 | 668.7 | [img](../../docs/p0-assets/r03-router_1280x800.jpg) |
| r03-router@390x844 | success | success | 0.0257 | 0.0091 | 0.961 | True | True | 131 | 374 | 94.2 | 665.7 | [img](../../docs/p0-assets/r03-router_390x844.jpg) |
| r04-fetch@1280x800 | success | success | 0.0083 | 0.0041 | 0.987 | True | True | 139 | 356 | 101.4 | 672.2 | [img](../../docs/p0-assets/r04-fetch_1280x800.jpg) |
| r04-fetch@390x844 | success | success | 0.0080 | 0.0034 | 0.988 | True | True | 135 | 357 | 93.3 | 661.1 | [img](../../docs/p0-assets/r04-fetch_390x844.jpg) |
| s01-typography@1280x800 | success | success | 0.0735 | 0.0565 | 0.834 | True | True | 142 | 422 | 112.6 | 689.2 | [img](../../docs/p0-assets/s01-typography_1280x800.jpg) |
| s01-typography@390x844 | success | success | 0.2009 | 0.1666 | 0.550 | True | True | 145 | 426 | 104.4 | 682.9 | [img](../../docs/p0-assets/s01-typography_390x844.jpg) |
| s02-tables@1280x800 | success | success | 0.0597 | 0.0445 | 0.825 | True | True | 130 | 392 | 108.3 | 674.6 | [img](../../docs/p0-assets/s02-tables_1280x800.jpg) |
| s02-tables@390x844 | success | success | 0.1066 | 0.0785 | 0.721 | True | True | 141 | 390 | 100.0 | 669.2 | [img](../../docs/p0-assets/s02-tables_390x844.jpg) |
| s03-forms@1280x800 | success | success | 0.0341 | 0.0315 | 0.880 | True | True | 152 | 385 | 105.7 | 686.6 | [img](../../docs/p0-assets/s03-forms_1280x800.jpg) |
| s03-forms@390x844 | success | success | 0.0711 | 0.0618 | 0.757 | True | True | 140 | 388 | 100.8 | 678.3 | [img](../../docs/p0-assets/s03-forms_390x844.jpg) |
| s04-images@1280x800 | success | success | 0.0106 | 0.0092 | 0.994 | True | True | 170 | 414 | 127.1 | 688.3 | [img](../../docs/p0-assets/s04-images_1280x800.jpg) |
| s04-images@390x844 | success | success | 0.0077 | 0.0030 | 0.988 | True | True | 136 | 359 | 114.1 | 671.0 | [img](../../docs/p0-assets/s04-images_390x844.jpg) |
| s05-article-list@1280x800 | success | success | 0.0223 | 0.0093 | 0.968 | True | True | 142 | 381 | 106.3 | 673.7 | [img](../../docs/p0-assets/s05-article-list_1280x800.jpg) |
| s05-article-list@390x844 | success | success | 0.0541 | 0.0225 | 0.921 | True | True | 144 | 385 | 97.2 | 668.9 | [img](../../docs/p0-assets/s05-article-list_390x844.jpg) |
| s06-landing@1280x800 | success | success | 0.0258 | 0.0132 | 0.963 | True | True | 155 | 472 | 105.3 | 674.4 | [img](../../docs/p0-assets/s06-landing_1280x800.jpg) |
| s06-landing@390x844 | success | success | 0.0476 | 0.0229 | 0.927 | True | True | 143 | 401 | 98.3 | 662.9 | [img](../../docs/p0-assets/s06-landing_390x844.jpg) |
| sr01-orders@1280x800 | success | success | 0.0332 | 0.0124 | 0.945 | True | True | 144 | 363 | 105.1 | 671.8 | [img](../../docs/p0-assets/sr01-orders_1280x800.jpg) |
| sr01-orders@390x844 | success | success | 0.0502 | 0.0218 | 0.926 | True | True | 124 | 364 | 96.9 | 664.7 | [img](../../docs/p0-assets/sr01-orders_390x844.jpg) |
| sr02-post@1280x800 | success | success | 0.0301 | 0.0151 | 0.959 | True | True | 146 | 416 | 109.7 | 683.8 | [img](../../docs/p0-assets/sr02-post_1280x800.jpg) |
| sr02-post@390x844 | success | success | 0.0758 | 0.0406 | 0.918 | True | True | 139 | 381 | 102.4 | 676.6 | [img](../../docs/p0-assets/sr02-post_390x844.jpg) |
| v01-board@1280x800 | success | success | 0.0136 | 0.0060 | 0.982 | True | False | 137 | 384 | 109.3 | 672.2 | [img](../../docs/p0-assets/v01-board_1280x800.jpg) |
| v01-board@390x844 | success | success | 0.0323 | 0.0129 | 0.955 | True | False | 148 | 371 | 103.0 | 664.2 | [img](../../docs/p0-assets/v01-board_390x844.jpg) |
| v02-settings@1280x800 | success | success | 0.0164 | 0.0077 | 0.967 | True | True | 130 | 396 | 102.5 | 663.9 | [img](../../docs/p0-assets/v02-settings_1280x800.jpg) |
| v02-settings@390x844 | success | success | 0.1040 | 0.0861 | 0.770 | True | True | 148 | 368 | 96.4 | 661.5 | [img](../../docs/p0-assets/v02-settings_390x844.jpg) |
