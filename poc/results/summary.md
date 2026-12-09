# P0 results summary (generated)

## Thresholds

| Criterion | Target | Actual | Met |
|---|---|---|---|
| Render success (no blank/crash/timeout) | >= 80% of cases | 48/48 = 100.0% (Chromium 48/48) | yes |
| Visual diff ratio <= 2% vs Chromium | >= 70% of cases | 12/48 = 25.0% | no |
| Peak memory vs Chromium (median per-page, cold) | <= 50% | 102.5 MB vs 671.6 MB = 15% | yes |
| Cold start vs Chromium (median, process start -> PNG) | <= 50% | 351 ms vs 392 ms = 89% | no |
| Deterministic output (10 warm runs, identical pixels) | 100% of successful cases | 46/48 | no |

Sensitivity: Chromium cold above starts after the Playwright driver is up. Adding the median driver start (126 ms) gives Servo/Chromium cold = 68%.

servo cold runs that failed (crash/timeout, each a fresh process; not part of the outcome above): 3/144 — s01-typography@1280x800, s05-article-list@390x844, v02-settings@1280x800

chromium cold runs that failed (crash/timeout, each a fresh process; not part of the outcome above): 0/144

Chromium deterministic (same rule): 44/48

Sensitivity: with a ±1 px placement tolerance (supplementary, not the threshold metric), 25/48 cases are <= 2% different.

## Medians across cases

| Metric | Servo | Chromium |
|---|---|---|
| Cold: process start -> PNG (ms) | 350.9 | 392.1 |
| Warm: native ready -> PNG (ms) | 85.5 | 149.7 |
| Warm: app-ready marker + 300 ms settle -> PNG (ms) | 397.3 | 502.0 |
| Peak RSS, cold single page (MB) | 102.5 | 671.6 |
| Peak RSS during a warm render (MB) | 317.8 | 733.2 |

## Per category

| Category | Cases | Servo success | Chromium success | Diff <= 2% | Median diff | Median diff ±1px | Median SSIM | Servo deterministic | Ready wrong (Servo / Chromium runs) |
|---|---|---|---|---|---|---|---|---|---|
| broken-layout | 4 | 4 | 4 | 2 | 0.0244 | 0.0135 | 0.960 | 4 | 0 / 0 |
| heavy-js | 4 | 4 | 4 | 1 | 0.0388 | 0.0246 | 0.903 | 2 | 40 / 40 |
| modern-css | 8 | 8 | 8 | 0 | 0.0529 | 0.0373 | 0.911 | 8 | 0 / 0 |
| nextjs-ssr | 4 | 4 | 4 | 1 | 0.0300 | 0.0138 | 0.957 | 4 | 20 / 20 |
| react-vite | 8 | 8 | 8 | 4 | 0.0175 | 0.0082 | 0.970 | 8 | 60 / 59 |
| static | 12 | 12 | 12 | 2 | 0.0508 | 0.0272 | 0.901 | 12 | 0 / 0 |
| server-rendered | 4 | 4 | 4 | 0 | 0.0417 | 0.0185 | 0.936 | 4 | 0 / 0 |
| vue | 4 | 4 | 4 | 2 | 0.0243 | 0.0103 | 0.961 | 4 | 40 / 40 |

## Throughput

| Engine | Parallel | Renders | Failures | Wall (s) | Pages/min | Peak RSS (MB) |
|---|---|---|---|---|---|---|
| servo | 1 | 48 | 0 | 35.32 | 81.5 | 230 |
| servo | 4 | 48 | 0 | 9.13 | 315.4 | 697 |
| servo | 8 | 48 | 0 | 5.12 | 562.9 | 1193 |
| chromium | 1 | 48 | 0 | 30.44 | 94.6 | 752 |
| chromium | 4 | 48 | 0 | 11.04 | 260.8 | 1507 |
| chromium | 8 | 48 | 0 | 8.41 | 342.5 | 2440 |

## Ready detection

| Engine | Warm runs | Native capture != settled capture (or marker missing) | Marker never seen | Marker not yet set at native capture |
|---|---|---|---|---|
| servo | 480 | 160 | 0 | 180 |
| chromium | 480 | 159 | 0 | 189 |

## Per case

| Case | Servo | Chromium | Diff | Diff ±1px | SSIM | Servo det. | Servo cold ms | Chromium cold ms | Servo RSS MB | Chromium RSS MB | Image |
|---|---|---|---|---|---|---|---|---|---|---|---|
| b01-overflow@1280x800 | success | success | 0.0327 | 0.0211 | 0.940 | True | 354 | 356 | 103.8 | 666.9 | [img](../../docs/p0-assets/b01-overflow_1280x800.jpg) |
| b01-overflow@390x844 | success | success | 0.0353 | 0.0195 | 0.940 | True | 348 | 352 | 96.1 | 659.7 | [img](../../docs/p0-assets/b01-overflow_390x844.jpg) |
| b02-overlap-offscreen@1280x800 | success | success | 0.0053 | 0.0023 | 0.992 | True | 348 | 381 | 99.9 | 665.4 | [img](../../docs/p0-assets/b02-overlap-offscreen_1280x800.jpg) |
| b02-overlap-offscreen@390x844 | success | success | 0.0162 | 0.0076 | 0.980 | True | 348 | 392 | 92.4 | 660.7 | [img](../../docs/p0-assets/b02-overlap-offscreen_390x844.jpg) |
| h01-canvas-chart@1280x800 | success | success | 0.0075 | 0.0036 | 0.991 | True | 322 | 401 | 116.8 | 672.5 | [img](../../docs/p0-assets/h01-canvas-chart_1280x800.jpg) |
| h01-canvas-chart@390x844 | success | success | 0.0204 | 0.0095 | 0.973 | True | 320 | 386 | 100.2 | 668.2 | [img](../../docs/p0-assets/h01-canvas-chart_390x844.jpg) |
| h02-iframes-animation@1280x800 | js_error | success | 0.0573 | 0.0398 | 0.833 | False | 394 | 440 | 132.1 | 697.7 | [img](../../docs/p0-assets/h02-iframes-animation_1280x800.jpg) |
| h02-iframes-animation@390x844 | js_error | success | 0.0852 | 0.0614 | 0.776 | False | 353 | 422 | 124.3 | 684.5 | [img](../../docs/p0-assets/h02-iframes-animation_390x844.jpg) |
| m01-grid@1280x800 | success | success | 0.0287 | 0.0213 | 0.926 | True | 359 | 381 | 109.8 | 682.9 | [img](../../docs/p0-assets/m01-grid_1280x800.jpg) |
| m01-grid@390x844 | success | success | 0.1066 | 0.0916 | 0.750 | True | 359 | 361 | 100.9 | 675.0 | [img](../../docs/p0-assets/m01-grid_390x844.jpg) |
| m02-flex@1280x800 | success | success | 0.0332 | 0.0194 | 0.940 | True | 353 | 374 | 112.1 | 665.1 | [img](../../docs/p0-assets/m02-flex_1280x800.jpg) |
| m02-flex@390x844 | success | success | 0.0693 | 0.0580 | 0.913 | True | 346 | 392 | 97.7 | 662.6 | [img](../../docs/p0-assets/m02-flex_390x844.jpg) |
| m03-sticky-responsive@1280x800 | success | success | 0.0451 | 0.0317 | 0.919 | True | 331 | 383 | 112.6 | 681.4 | [img](../../docs/p0-assets/m03-sticky-responsive_1280x800.jpg) |
| m03-sticky-responsive@390x844 | success | success | 0.0843 | 0.0594 | 0.839 | True | 326 | 398 | 105.2 | 679.6 | [img](../../docs/p0-assets/m03-sticky-responsive_390x844.jpg) |
| m04-webfonts-vars@1280x800 | js_error | success | 0.0430 | 0.0222 | 0.910 | True | 326 | 451 | 115.1 | 685.0 | [img](../../docs/p0-assets/m04-webfonts-vars_1280x800.jpg) |
| m04-webfonts-vars@390x844 | js_error | success | 0.0607 | 0.0429 | 0.885 | True | 343 | 423 | 102.1 | 680.2 | [img](../../docs/p0-assets/m04-webfonts-vars_390x844.jpg) |
| n01-hydration@1280x800 | success | success | 0.0108 | 0.0050 | 0.986 | True | 362 | 395 | 111.6 | 678.9 | [img](../../docs/p0-assets/n01-hydration_1280x800.jpg) |
| n01-hydration@390x844 | success | success | 0.0351 | 0.0153 | 0.951 | True | 357 | 400 | 106.5 | 671.6 | [img](../../docs/p0-assets/n01-hydration_390x844.jpg) |
| n02-streaming@1280x800 | success | success | 0.0249 | 0.0124 | 0.964 | True | 479 | 511 | 106.3 | 671.8 | [img](../../docs/p0-assets/n02-streaming_1280x800.jpg) |
| n02-streaming@390x844 | success | success | 0.0748 | 0.0340 | 0.878 | True | 472 | 472 | 99.2 | 667.6 | [img](../../docs/p0-assets/n02-streaming_390x844.jpg) |
| r01-dashboard@1280x800 | success | success | 0.0133 | 0.0074 | 0.979 | True | 335 | 375 | 97.8 | 666.1 | [img](../../docs/p0-assets/r01-dashboard_1280x800.jpg) |
| r01-dashboard@390x844 | success | success | 0.0280 | 0.0152 | 0.956 | True | 372 | 380 | 91.1 | 658.7 | [img](../../docs/p0-assets/r01-dashboard_390x844.jpg) |
| r02-wizard@1280x800 | success | success | 0.0216 | 0.0156 | 0.952 | True | 354 | 396 | 110.3 | 676.4 | [img](../../docs/p0-assets/r02-wizard_1280x800.jpg) |
| r02-wizard@390x844 | success | success | 0.0593 | 0.0387 | 0.865 | True | 345 | 381 | 102.3 | 672.3 | [img](../../docs/p0-assets/r02-wizard_390x844.jpg) |
| r03-router@1280x800 | success | success | 0.0083 | 0.0033 | 0.987 | True | 361 | 373 | 101.2 | 668.0 | [img](../../docs/p0-assets/r03-router_1280x800.jpg) |
| r03-router@390x844 | success | success | 0.0257 | 0.0091 | 0.961 | True | 368 | 365 | 94.4 | 664.5 | [img](../../docs/p0-assets/r03-router_390x844.jpg) |
| r04-fetch@1280x800 | success | success | 0.0083 | 0.0041 | 0.987 | True | 353 | 383 | 101.3 | 663.0 | [img](../../docs/p0-assets/r04-fetch_1280x800.jpg) |
| r04-fetch@390x844 | success | success | 0.0080 | 0.0034 | 0.988 | True | 410 | 352 | 93.0 | 661.2 | [img](../../docs/p0-assets/r04-fetch_390x844.jpg) |
| s01-typography@1280x800 | success | success | 0.0735 | 0.0565 | 0.834 | True | 371 | 458 | 113.4 | 688.3 | [img](../../docs/p0-assets/s01-typography_1280x800.jpg) |
| s01-typography@390x844 | success | success | 0.2009 | 0.1666 | 0.550 | True | 345 | 425 | 101.8 | 681.6 | [img](../../docs/p0-assets/s01-typography_390x844.jpg) |
| s02-tables@1280x800 | success | success | 0.0597 | 0.0445 | 0.825 | True | 348 | 381 | 107.6 | 671.2 | [img](../../docs/p0-assets/s02-tables_1280x800.jpg) |
| s02-tables@390x844 | success | success | 0.1066 | 0.0785 | 0.721 | True | 347 | 365 | 99.6 | 669.6 | [img](../../docs/p0-assets/s02-tables_390x844.jpg) |
| s03-forms@1280x800 | success | success | 0.0341 | 0.0315 | 0.880 | True | 356 | 409 | 105.9 | 681.8 | [img](../../docs/p0-assets/s03-forms_1280x800.jpg) |
| s03-forms@390x844 | success | success | 0.0711 | 0.0618 | 0.757 | True | 344 | 388 | 101.0 | 681.7 | [img](../../docs/p0-assets/s03-forms_390x844.jpg) |
| s04-images@1280x800 | success | success | 0.0106 | 0.0092 | 0.994 | True | 380 | 420 | 127.1 | 689.0 | [img](../../docs/p0-assets/s04-images_1280x800.jpg) |
| s04-images@390x844 | success | success | 0.0077 | 0.0030 | 0.988 | True | 343 | 395 | 114.2 | 671.6 | [img](../../docs/p0-assets/s04-images_390x844.jpg) |
| s05-article-list@1280x800 | success | success | 0.0223 | 0.0093 | 0.968 | True | 349 | 395 | 107.5 | 669.2 | [img](../../docs/p0-assets/s05-article-list_1280x800.jpg) |
| s05-article-list@390x844 | success | success | 0.0541 | 0.0225 | 0.921 | True | 348 | 392 | 97.5 | 668.2 | [img](../../docs/p0-assets/s05-article-list_390x844.jpg) |
| s06-landing@1280x800 | success | success | 0.0258 | 0.0132 | 0.963 | True | 379 | 398 | 105.9 | 674.7 | [img](../../docs/p0-assets/s06-landing_1280x800.jpg) |
| s06-landing@390x844 | success | success | 0.0476 | 0.0229 | 0.927 | True | 353 | 387 | 98.9 | 661.4 | [img](../../docs/p0-assets/s06-landing_390x844.jpg) |
| sr01-orders@1280x800 | success | success | 0.0332 | 0.0124 | 0.945 | True | 335 | 385 | 104.9 | 669.5 | [img](../../docs/p0-assets/sr01-orders_1280x800.jpg) |
| sr01-orders@390x844 | success | success | 0.0502 | 0.0218 | 0.926 | True | 349 | 376 | 96.9 | 667.0 | [img](../../docs/p0-assets/sr01-orders_390x844.jpg) |
| sr02-post@1280x800 | success | success | 0.0301 | 0.0151 | 0.959 | True | 363 | 393 | 110.2 | 680.0 | [img](../../docs/p0-assets/sr02-post_1280x800.jpg) |
| sr02-post@390x844 | success | success | 0.0758 | 0.0406 | 0.918 | True | 345 | 393 | 102.2 | 674.4 | [img](../../docs/p0-assets/sr02-post_390x844.jpg) |
| v01-board@1280x800 | success | success | 0.0136 | 0.0060 | 0.982 | True | 357 | 408 | 109.5 | 672.7 | [img](../../docs/p0-assets/v01-board_1280x800.jpg) |
| v01-board@390x844 | success | success | 0.0323 | 0.0129 | 0.955 | True | 358 | 400 | 102.5 | 672.0 | [img](../../docs/p0-assets/v01-board_390x844.jpg) |
| v02-settings@1280x800 | success | success | 0.0164 | 0.0077 | 0.967 | True | 346 | 364 | 102.5 | 671.6 | [img](../../docs/p0-assets/v02-settings_1280x800.jpg) |
| v02-settings@390x844 | success | success | 0.1040 | 0.0861 | 0.770 | True | 331 | 383 | 95.9 | 664.9 | [img](../../docs/p0-assets/v02-settings_390x844.jpg) |
