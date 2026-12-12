# P0.5 layout-bug detection: Servo pre-check vs Chromium ground truth

This report contains measurements only. The question is whether Servo can serve as the fast pre-check of a hybrid setup (Servo inside the agent loop, Chromium as the final check before a PR). The owner decides between: adopt the hybrid, a hybrid limited to some bug types or page kinds, or Plan B.

Blocks between `<!-- p0_5:NAME -->` markers are generated from `poc/results/p0_5/` by `python -m p0_5.analyze`. Do not hand-edit them.

## Reproduce

```sh
make p0_5        # same as ./poc/run_p0_5.sh
make p0_5-quick  # smoke run: 4 pairs, 2 P0 pages, 2 runs each, output in /tmp/p0_5-quick
```

- **Prerequisites:** same as P0 (see [p0-feasibility.md](p0-feasibility.md#reproduce)).
- **What it does:** the same setup steps as P0 (Servo probe build, Playwright Chromium, `npm ci && npm run build` for the fixture apps). Then `python -m p0_5.run` runs the benchmark and the analysis.
- **Outputs:**
  - Raw rows: `poc/results/p0_5/`.
    - `renders.csv`: one row per render.
    - `checks.csv`: one row per before/after check.
    - `findings.csv`: every new finding.
    - `cases.csv`, `agreement.csv`, `determinism.csv`.
    - `run_meta.json`: the environment.
  - Generated summary: `summary.md` and `summary.json`.
  - Failure images: `docs/p0_5-assets/`.
  - Per-render PNGs and detector JSON: under `$RENDERSIFT_WORK_DIR/runs/` (unset: the system temp dir; never the repo tree, see [p0_7-crash-retry.md](p0_7-crash-retry.md)). They are not committed.
- **Duration (Apple M4):**
  - **Full benchmark:** 2455 s, about 41 minutes, for 1680 renders per engine, plus about a minute of analysis. The fixed 300 ms settle is the largest single part, 38% of Servo render time and 47% of Chromium render time. See `run_meta.json`.
  - **`make p0_5-quick`:** 6 min 5 s in an independent re-run. Of that, 3 min 24 s was a Servo rebuild and 152 s was the run itself.
  - **Setup:** `cargo build` uses the normal `CARGO_HOME`, as in P0. A cold cache means a full Servo build, which P0 measured.

## Method

### Fixtures

The repo has 30 before/after pairs, all written for this repo. They are listed in [`poc/fixtures/p0_5/pairs.json`](../poc/fixtures/p0_5/pairs.json). `?v=before|after` selects the variant, which adds a class to `<html>`.

- **20 bug pairs:** two for each of the 10 bug types in the brief. `before` renders correctly and `after` is broken. Each pair names the finding type that counts as a hit, and the `target` element id the finding must land on.
- **10 clean pairs:** harmless changes: color, copy text, spacing within bounds, an added item that fits.
- **Frameworks:**

  | Framework | Pairs | Location |
  |---|---|---|
  | Static HTML | 19 | `poc/fixtures/p0_5/static/` |
  | React/Vite | 6 | `apps/react/p5.html` |
  | Vue/Vite | 5 | `apps/vue/p5.html` |

  Every page uses the shared "Ledgerly" theme (`p0_5/p5.css`) and the P0 font and ready-marker setup.
- **Cases:** both viewports, 1280x800 and 390x844, giving 60 pair x viewport cases. Each case is checked 5 times, warm, per engine.
- **Fixture integrity:** fixtures were only adjusted against Chromium output and screenshots, never against Servo.

  | Pair | Seen in Chromium | Fix |
  |---|---|---|
  | b02 | did not overflow at 1280 | longer text |
  | b06 | not offscreen at 1280 | `translateX(-100vw)` |
  | b10, c09 | tabs overflowed in `before` at 390 | `overflow-x: auto` |
  | React pages | P0 `app.css` leaked in through a shared import | hooks inlined |

  The detector was also fixed twice against Chromium output:
  - b16: a layered element hidden by a higher layer was skipped.
  - b18: grid columns are now taken from the modal-width items.

  Servo output was not looked at before these fixes.

### One render contract, both engines

The sequence is: navigate → `load` event → poll `window.__p0Ready` (the P0 fixture marker) → evaluate the **stabilizer** → wait 300 ms → viewport screenshot → evaluate the **detector**.

- **Servo:** inside `poc/servo-render` (libservo 0.8.0, `WebView::evaluate_javascript`).
- **Chromium:** Playwright (`page.evaluate`, `page.screenshot`).

Both get byte-identical JS text, loaded from `poc/fixtures/shared/`.

### Detector (`rs-detect.js`)

One JavaScript expression walks the DOM using `getBoundingClientRect`, `getComputedStyle`, scroll/client sizes, `elementFromPoint` and `naturalWidth/Height`. It returns `{meta, findings: [{type, selector, ids, rect, related, related_ids, detail}], probes}`.

| Finding type | Rule (short) |
|---|---|
| `horizontal-overflow` | Two variants:<ul><li>Page level: the document is wider than the viewport. The outermost elements past the right edge are reported.</li><li>Element level: `scrollWidth > clientWidth` with `overflow: visible`.</li></ul> |
| `clipped-text` | `overflow: hidden/clip` and the content is larger than the box, on an element with text |
| `offscreen` | content is entirely outside the viewport left, top or right edge (below the fold is not a bug), and no ancestor clips it |
| `collapsed` | an element with content or a replaced element whose width or height is < 1 px |
| `overlap` | the visible boxes of two in-flow content leaves intersect (ancestor/descendant pairs are skipped) |
| `covered-by-fixed` | a fixed/sticky layer intersects in-flow content and `elementFromPoint` hits the layer |
| `occluded` | 5-point `elementFromPoint` sampling finds a leaf hidden under a different layer |
| `nav-wrap` | nav links or buttons spread over more than one row, or a single item is wrapped to more than one line |
| `misaligned` | flex-row or grid items whose start, center or end edge is more than 2 px off the row or column median |
| `aspect-ratio` | `object-fit: fill` with the rendered ratio more than 5% off the natural ratio |

`selector` is `#id` or a `tag:nth-of-type` chain anchored at the nearest id. `ids` is the element's ancestor id chain.

### Rules (fixed before the full run)

- **New finding:** an `after` finding whose `(type, selector)` is absent from `before`, for the same engine and the same run.
- **Hit (lenient):** a new finding whose type equals the pair's bug type and where the target id is on the finding's element, on one of its ancestors (`ids`), or on the related element's ancestor chain (`related_ids`, e.g. the covering layer of an overlap). A case counts as detected only if it hits in **every** run. The recall and threshold numbers use this rule. A strict `selector == #target` rule misses 12 of 40 cases per engine, where the finding landed on a descendant of the target or matched only through the related element; [How closely the hit lands](#how-closely-the-hit-lands-on-the-declared-target) reports recall at the element and strict levels too.
- **Recall:** detected bug cases / 40. **Servo recall** in the threshold table is measured against the cases Chromium detects.
- **False positive:** a clean case with ≥ 1 new finding in **any** run.
- **Agreement:** set comparison of `(type, selector)` keys between engines, on run 0. Reported both for new findings and for all `after` findings.
- **Localization:** the same-engine before/after pixel diff (P0 rule: any channel moves > 25) touches the target's rect, before or after, clipped to the viewport (run 0).
- **Time per check:** (reported as "warm check") harness wall clock of the before render + the after render (each includes load, ready wait, stabilizer, 300 ms settle, screenshot and detector), plus the diff. Warm, with one warm-up render per engine discarded. Servo and Chromium never run at the same time.

### Where the detector setup differs between engines

The detector and stabilizer JS is identical. These are all the differences around it:

1. **Script evaluation:**
   - Servo: `WebView::evaluate_javascript`, returning a `JSValue::String`.
   - Chromium: `page.evaluate`, returning a Python `str`.

   Both run in the page's main world.
2. **`waapi` switch:** cancels `document.getAnimations()`. Servo 0.8 has no `getAnimations`, so this is a no-op there; the script feature-detects it. The only WAAPI animation in the fixtures (h02's pulse, 2 × 300 ms) has finished before the ready marker.
3. **`restyle` switch:** only has a visible effect on Servo. It works around a Servo 0.8 bug (see Determinism). On Chromium the restyled elements are already at rest.
4. **Caret:**
   - Chromium's `page.screenshot` hides the caret by default (`caret="hide"`).
   - Servo relies on the stabilizer's `caret-color: transparent` plus `blur()`.

   No fixture focuses an input.
5. **Not emulated on either engine:**
   - `prefers-reduced-motion`: Servo has no such media feature.
   - Clock freezing: Servo has no equivalent of `page.clock`.
6. **APIs the detector avoids on both:**
   - `Range.getBoundingClientRect`: Servo returns the block box, not the text box.
   - `getAnimations` and `checkVisibility`: missing in Servo.
7. **Screenshots:**
   - Servo: `WebView::take_screenshot`.
   - Chromium: `page.screenshot`.

   Both are viewport-only, at device scale factor 1.
8. **Timing columns:**
   - `t_total_ms` is the harness wall clock on both engines.
     - Chromium: includes context create and close.
     - Servo: includes the stdio job round trip, a per-job webview, a `page_errors` evaluation after the probe, and a **fixed 200 ms teardown spin** that `servo-render` runs after every job (the teardown is unchanged from P0; the binary gained the P0.5 job options listed in the PR), so Servo can tear the pipeline down.
   - So "warm check time" (sum of `t_total_ms` plus the diff) charges Servo about 400 ms per check that Chromium does not pay. "Time to findings" stops at the detector output on both engines and leaves out the post-capture teardown.
     - Servo: `t_settled_ms + t_probe_ms`.
     - Chromium: `t_probe_ms`, which is cumulative.
   - Both figures are reported. Medians and p90 are nearest-rank: the ⌈q·n⌉-th smallest value.
   - Time to findings is a composite: it adds the harness-side `t_diff_ms` to the two render figures.
   - `t_probe_ms` is measured differently:
     - Servo: the detector evaluation alone.
     - Chromium: time since the job start.

     Use `detector_ms`, the time measured inside the page, to compare detector cost.
9. **Timing setup asymmetries** (none of them is corrected for):
   - Rendering backend: Servo runs with software rendering; Chromium runs headless with its own default compositor. The timing compares these two setups, not the same rendering backend.
   - Settle: Servo spins its event loop for the 300 ms settle; Chromium awaits `asyncio.sleep` while the browser runs on its own.
   - Clocks: Servo's `t_load_ms`/`t_settled_ms`/`t_probe_ms` start inside the `servo-render` process, so they exclude the stdio round trip; Chromium's are measured from Python around Playwright calls.
   - Deadlines: Servo shares one deadline across load and the ready marker, then starts a new one for the screenshot. Chromium uses a per-call timeout for `goto` and the screenshot and a start-based deadline for the marker. This only matters when a page is slow; no render timed out.

## Results

### Thresholds (proposed in the brief; the owner decides)

<!-- p0_5:thresholds -->
| Metric (proposed threshold) | Threshold | Result | Met |
|---|---|---|---|
| Servo recall (of bugs Chromium detects) | >= 90% | 100% | yes |
| Servo false positives (of clean cases) | <= 10% | 0% | yes |
| Servo diff localizes the bug (of bug cases) | >= 90% | 95.0% | yes |
| Deterministic output after stabilization, exact pixels (both engines, P0 + P0.5 fixtures; superseded, see below) | >= 100% | 97.0% | **no** |
<!-- /p0_5:thresholds -->

**Determinism criterion (owner decision after P0.5):** deterministic within tolerance (max 7/255 channel drift, findings identical). On the same `full` renders this is 168/168 on both engines, so the 100% threshold is met. The largest drift between runs is 7/255 on Chromium (`v01-board@1280`) and 1/255 on Servo, re-read from P0.5's PNGs by P0.6 ([p0_6-teardown.md](p0_6-teardown.md)). The exact-pixel row above is kept as measured.

### Headline

<!-- p0_5:headline -->
| | Servo | Chromium |
|---|---|---|
| Recall (bug type, target id on the finding's or related element or their ancestors, every run; stricter levels in the match table), 40 bug cases | 100% | 100% |
| False positives, 20 clean cases | 0% | 0% |
| Localization (same-engine diff touches the bug), 40 bug cases | 95.0% | 95.0% |
| Warm check time (before + after + detector + diff), median / p90 | 1351.2 / 1572.9 ms | 1007.8 / 1329.1 ms |
| Warm time to findings (same, excluding post-capture teardown; see Method, engine differences item 8), median / p90 | 929.9 / 1151.3 ms | 997.6 / 1318.7 ms |
| Detector run time in the page (pair renders), median / p90 | 5.0 / 8.0 ms | 2.0 / 2.0 ms |

Finding-by-finding agreement on the new findings (run 0, all 60 cases): 86 match, 1 Servo-only, 0 Chromium-only. On every `after` finding (including pre-existing ones): 106 match, 1 Servo-only, 0 Chromium-only.

- Bugs Chromium itself misses: none
- Chromium-detected bugs Servo misses: none
- Bugs only Servo detects: none
- Clean cases with a new finding: Servo none; Chromium none
- Hits that fire in some runs only: Servo none; Chromium none
- Localization misses: Servo `b01-promo-overflow@1280x800`, `b18-grid-shift@390x844`; Chromium `b01-promo-overflow@1280x800`, `b18-grid-shift@390x844`
<!-- /p0_5:headline -->

### Per bug type

Recall and localization are counted over cases (2 pairs x 2 viewports = 4 per type). Agreement counts new-finding keys on run 0.

<!-- p0_5:per_type -->
| Type | Cases | Recall Servo | Recall Chromium | Servo of Chromium hits | FP Servo | FP Chromium | Agreement match / Servo-only / Chromium-only | Localized Servo | Localized Chromium |
|---|---|---|---|---|---|---|---|---|---|
| horizontal overflow (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 16 / 0 / 0 | 3/4 | 3/4 |
| element overlap (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 8 / 1 / 0 | 4/4 | 4/4 |
| off-screen element (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 4 / 0 / 0 | 4/4 | 4/4 |
| clipped/truncated text (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 14 / 0 / 0 | 4/4 | 4/4 |
| mobile nav wrap (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 10 / 0 / 0 | 4/4 | 4/4 |
| fixed/sticky header covers content (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 4 / 0 / 0 | 4/4 | 4/4 |
| zero-size/collapsed (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 4 / 0 / 0 | 4/4 | 4/4 |
| z-index hiding (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 12 / 0 / 0 | 4/4 | 4/4 |
| grid/flex misalignment (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 4 / 0 / 0 | 3/4 | 3/4 |
| image aspect ratio (bug) | 4 | 4/4 | 4/4 | 4/4 |  |  | 10 / 0 / 0 | 4/4 | 4/4 |
| color change (clean) | 6 |  |  |  | 0/6 | 0/6 | 0 / 0 / 0 |  |  |
| copy text change (clean) | 4 |  |  |  | 0/4 | 0/4 | 0 / 0 / 0 |  |  |
| spacing within bounds (clean) | 6 |  |  |  | 0/6 | 0/6 | 0 / 0 / 0 |  |  |
| added item that fits (clean) | 4 |  |  |  | 0/4 | 0/4 | 0 / 0 / 0 |  |  |
<!-- /p0_5:per_type -->

### How closely the hit lands on the declared target

The headline hit rule is lenient: a finding counts as a hit when it has the right type and the target id appears either on the finding's element or one of its ancestors, or on the related element or one of its ancestors (`ids` / `related_ids` in `rs-detect.js`). The stricter levels below come from the same run, with no re-run. The 12 strict misses per engine are the same cases on both engines:

- **8 match through an ancestor of the finding's element:** b10 `#tabs`, b15 `#menu`, b16 `#dialog` and b20 `#team`, at both viewports. In these cases the finding landed on a descendant of the target (for example a finding on `#tabs > button`). b10 also matches through the related element, which is `#tabs` itself.
- **4 match only through the overlap's related element:** b03, where the finding is on `#inv-title` and the related element is the target `#price-badge`; and b04, where the finding is on a descendant of `#hero` and the related element is a descendant of the target `#features`. Both are `overlap` cases, which is why overlap is 0/4 at the element level.

<!-- p0_5:match -->
| Type | Cases | Lenient (headline rule) Servo / Chromium | Element or its ancestor Servo / Chromium | Element itself (strict) Servo / Chromium |
|---|---|---|---|---|
| horizontal overflow | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| element overlap | 4 | 4/4 / 4/4 | 0/4 / 0/4 | 0/4 / 0/4 |
| off-screen element | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| clipped/truncated text | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| mobile nav wrap | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 2/4 / 2/4 |
| fixed/sticky header covers content | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| zero-size/collapsed | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| z-index hiding | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 0/4 / 0/4 |
| grid/flex misalignment | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 4/4 / 4/4 |
| image aspect ratio | 4 | 4/4 / 4/4 | 4/4 / 4/4 | 2/4 / 2/4 |
| **all bug types** | 40 | 40/40 / 40/40 | 36/40 / 36/40 | 28/40 / 28/40 |
<!-- /p0_5:match -->

## Determinism

### Cause

P0 published 46/48 (Servo) and 44/48 (Chromium) deterministic pages without a stabilizer, under its pixel-and-file-hash rule ([p0-feasibility.md](p0-feasibility.md), Determinism). The `none` rows below are P0.5's own unstabilized re-measure of the same pages: Servo 46/48, Chromium **43/48**. The extra Chromium case is `v02-settings@390x844`: 1 image in P0, 2 images in the re-measure, and the 2 images are within the P0 diff tolerance.

- **The main cause is h02's infinite CSS animations.** The page has a spinner (0.8 s loop) and a marquee (12 s loop). The changing pixels fall inside those two boxes (bbox `88,103,1104,281` at 1280). Both engines capture whatever frame is current at screenshot time.
- **Chromium:** turning CSS animations off is enough (`animations` = 1 distinct image in the ablation).
- **Servo 0.8 has a second problem.** With `animation: none !important` applied, `getComputedStyle(el).animationName` reads `none`, yet the element keeps the transform of the last animated frame. A probe across runs read a different spinner matrix each time and a marquee `translateX` between about −52 and −56 px. So `animations`, `waapi` and `css` all still give 10 distinct images out of 10.
  - **Fix:** the `restyle` switch removes and re-inserts each element that had an animation running, which forces a fresh style. After that, Servo gives 1 distinct image.
  - On Chromium the switch causes no visible change.
  - Elements that contain an iframe, video, canvas, object or embed are skipped, because re-inserting would reload or clear them. No such element has an animation in the fixtures. On real pages this is a gap.
- **Remaining non-identical images are all below the P0 diff tolerance.** No channel moves by more than 25, and the detector output is the same in every run.
  - **Chromium `v01-board@1280`:** the cause is not isolated. No stabilizer switch removes it; `full` still gives 3 images and `css` gives 2. Without the stabilizer the changing pixels form a 3-px-wide column (bbox `474,300,3,117`).
  - **Servo P0.5 pairs:** 9 of 120 render cases (case × variant, 5 runs each) are not pixel-identical. 8 of the 9 are at 390x844 (b08, b12, b18, c08). The cause is not isolated. The changing pixels never move a channel by more than 25.
- **Result.**
  - With `full` stabilization, both engines are 100% identical within the P0 tolerance on P0 (10 runs) and P0.5 (5 runs). Detector output is 100% identical.
  - Exact-pixel identity is lower: Chromium 47/48 P0 and 120/120 P0.5; Servo 48/48 P0 and 111/120 P0.5.
  - The proposed 100% threshold is therefore **not met** on exact pixels and **met** within tolerance.
  - The owner chose the tolerance rule: deterministic within tolerance (max 7/255 channel drift, findings identical). The largest drift measured here is 7/255 (Chromium `v01-board@1280`); Servo's is 1/255.

### Rates before and after stabilization

P0's rule needed both one decoded-pixel hash **and** one PNG file hash over every run. P0.5's headline column ("Pixel-identical") uses the decoded-pixel hash only. The "PNG file bytes identical too" column applies P0's full rule; it gives the same count in every row. Runs: 10 for the P0 pages, 5 for the P0.5 pairs. `none` means no stabilizer, which is how P0 ran.

<!-- p0_5:determinism -->
| Engine | Fixture set | Stabilization | Cases | Pixel-identical over all runs | PNG file bytes identical too (P0 rule) | Identical within the P0 diff tolerance (no channel moves > 25) | Detector output identical |
|---|---|---|---|---|---|---|---|
| chromium | P0 pages, re-measured in P0.5 (48 page x viewport) | full | 48 | 47/48 (97.9%) | 47/48 | 48/48 | 48/48 |
| chromium | P0 pages, re-measured in P0.5 (48 page x viewport) | none | 48 | 43/48 (89.6%) | 43/48 | 45/48 | 48/48 |
| chromium | P0.5 pairs (120 renders: case x before/after) | full | 120 | 120/120 (100%) | 120/120 | 120/120 | 120/120 |
| servo | P0 pages, re-measured in P0.5 (48 page x viewport) | full | 48 | 48/48 (100%) | 48/48 | 48/48 | 48/48 |
| servo | P0 pages, re-measured in P0.5 (48 page x viewport) | none | 48 | 46/48 (95.8%) | 46/48 | 46/48 | 47/48 |
| servo | P0.5 pairs (120 renders: case x before/after) | full | 120 | 111/120 (92.5%) | 111/120 | 120/120 | 120/120 |

Unstable cases (distinct images over the runs, bounding box x,y,w,h of the changing pixels):

- chromium det/full: v01-board@1280x800 (3 variants, bbox sub-tolerance)
- chromium det/none: h02-iframes-animation@1280x800 (4 variants, bbox 88,108,1104,275)
- chromium det/none: h02-iframes-animation@390x844 (4 variants, bbox 16,77,358,487)
- chromium det/none: v01-board@1280x800 (3 variants, bbox 474,300,3,117)
- chromium det/none: v01-board@390x844 (2 variants, bbox sub-tolerance)
- chromium det/none: v02-settings@390x844 (2 variants, bbox sub-tolerance)
- servo det/none: h02-iframes-animation@1280x800 (10 variants, bbox 88,103,1104,281)
- servo det/none: h02-iframes-animation@390x844 (10 variants, bbox 16,77,358,488)
- servo pairs/full: b08-button-clipped@390x844/after (2 variants, bbox sub-tolerance)
- servo pairs/full: b08-button-clipped@390x844/before (4 variants, bbox sub-tolerance)
- servo pairs/full: b12-header-grows@390x844/after (3 variants, bbox sub-tolerance)
- servo pairs/full: b12-header-grows@390x844/before (3 variants, bbox sub-tolerance)
- servo pairs/full: b18-grid-shift@1280x800/after (2 variants, bbox sub-tolerance)
- servo pairs/full: b18-grid-shift@390x844/after (3 variants, bbox sub-tolerance)
- servo pairs/full: b18-grid-shift@390x844/before (3 variants, bbox sub-tolerance)
- servo pairs/full: c08-theme-color@390x844/after (5 variants, bbox sub-tolerance)
- servo pairs/full: c08-theme-color@390x844/before (4 variants, bbox sub-tolerance)
<!-- /p0_5:determinism -->

### Ablation: one switch at a time (10 runs, 1280x800)

<!-- p0_5:ablation -->
| Engine | Page | `none` | `animations` | `transitions` | `waapi` | `css` | `full` |
|---|---|---|---|---|---|---|---|
| chromium | h02-iframes-animation@1280x800 | 3 | 1 | 3 | 1 | 1 | 1 |
| chromium | v01-board@1280x800 | 3 | 3 | 3 | 3 | 2 | 3 |
| servo | h02-iframes-animation@1280x800 | 10 | 10 | 10 | 10 | 10 | 1 |
| servo | v01-board@1280x800 | 1 | 1 | 1 | 1 | 1 | 1 |

Cells = distinct screenshots over the runs (1 = deterministic).
<!-- /p0_5:ablation -->

## Failure screenshots

Each image is a 2x2 grid:
- Rows: Servo, Chromium.
- Columns: before, after.
- The target element is outlined in red. Run 0.

<!-- p0_5:failures -->
- **servo diff does not localize the bug**, `b01-promo-overflow@1280x800`: ![b01-promo-overflow@1280x800](p0_5-assets/b01-promo-overflow_1280x800_servo_diff.jpg)
- **chromium diff does not localize the bug**, `b01-promo-overflow@1280x800`: ![b01-promo-overflow@1280x800](p0_5-assets/b01-promo-overflow_1280x800_chromium_diff.jpg)
- **servo diff does not localize the bug**, `b18-grid-shift@390x844`: ![b18-grid-shift@390x844](p0_5-assets/b18-grid-shift_390x844_servo_diff.jpg)
- **chromium diff does not localize the bug**, `b18-grid-shift@390x844`: ![b18-grid-shift@390x844](p0_5-assets/b18-grid-shift_390x844_chromium_diff.jpg)
<!-- /p0_5:failures -->

## Options (with numbers; not a recommendation)

All numbers are for warm checks on one Apple M4 (10 cores, 32 GB), measured one engine at a time.
- A "check" is the before render plus the after render plus the detector and the diff.
- Each render includes a fixed 300 ms settle, so 600 ms of every check is that wait.
- "Time to findings" leaves out the post-capture teardown. Servo's harness spends a fixed 200 ms per render on it (see Method, engine differences items 8 and 9; the timing compares these two setups, not the same rendering backend).

| | Servo pre-check | Chromium |
|---|---|---|
| Recall (40 bug cases) | 40/40 | 40/40 |
| False positives (20 clean cases) | 0/20 | 0/20 |
| New findings: match / one engine only | 86 / 1 / 0 | — |
| Localization | 38/40 | 38/40 |
| Warm check, median / p90 (incl. teardown) | 1351 / 1573 ms | 1008 / 1329 ms |
| Warm time to findings, median / p90 | 930 / 1151 ms | 998 / 1319 ms |
| Deterministic within tolerance (max 7/255 channel drift, findings identical), `full` | 168/168 | 168/168 |

1. **Adopt the hybrid** (Servo in the agent loop, Chromium before the PR).
   - On these fixtures Servo found every bug Chromium found, with no false positives.
   - **Speed:**
     - Measured to the detector output, Servo is about 7% faster at the median (−68 ms) and about 13% faster at p90 (−167 ms).
     - Measured to the end of the harness job, Servo is about 34% slower (+343 ms). That gap is the fixed 200 ms per-render teardown in `servo-render`.
     - A production pre-check would have to remove or overlap that teardown to get the faster figure. This run does not show that it can be removed safely; P0.6 ([p0_6-teardown.md](p0_6-teardown.md)) re-measures it.
     - With 600 ms of every check spent on the fixed settle, the warm speed difference is small either way.
   - **Cost of the two-engine setup:** the `restyle` workaround for Servo, and the single disagreement. On b04@1280, Servo reports an extra `occluded` finding on `#hero > p`. Servo's 5-point sample finds 3 of 5 points covered by `#features > h2`. Chromium does not report the finding, so its count is at most 2 of 5; the detector records counts only above 50%. Text metrics differ: the `h2` box is 28 px tall on Servo and 26 px on Chromium. The point that flips was not isolated. The `overlap` hit itself agrees.
2. **Hybrid limited to some types or page kinds.** No bug type separates the engines: all 10 types are 4/4 on both. The limits that appear here apply to both engines equally:
   - Diff localization cannot see bugs outside the viewport (b01@1280: overflow to the right; b18@390: the shifted card is below the fold; diff = 0 px on both engines).
   - The `restyle` workaround skips animated media containers.

   A limited hybrid would therefore be limited by page kind (static and animation-free pages), not by bug type.
3. **Plan B (Chromium only).**
   - Same recall, false-positive and localization numbers.
   - Warm check: 1008 ms median, or 998 ms to findings.
   - One engine and no Servo workaround.
   - What it gives up is whatever P0 measured in Servo's favour, such as cold start, footprint and an embeddable library.

## Not measured, and why

- **Real-world pages:** every fixture is self-written so the repo can stay public. The bugs are deliberate and clear-cut. Subtle real-world regressions such as 1-px shifts and font fallback are not covered.
- **Full-page (below-the-fold) screenshots:** both engines capture only the viewport. Localization therefore cannot see a bug outside the first screen. This is visible in the localization misses.
- **Parallel checks and memory:** these are measured in P0 and not repeated here.
- **Cold start:** every check is warm, which matches the agent-loop use.
- **The clean pairs are not a controlled near-miss set.** Three of the ten are paint-only (c01 button color, c06 card shadow, c08 theme color) and cannot trip a geometry check. The others move geometry (c02 and c09 copy length, c03 card spacing, c04 list item, c05 nav weight, c07 added row, c10 grid gap), but none was built to sit just under a detector threshold. A separate near-miss set was measured afterwards; see "Near-miss clean set" below.
- **The bugs are deliberately clear.** Each `after` breaks layout well past the detector thresholds (2 px misalignment, 5% aspect ratio). That likely helps recall on both engines; 40/40 is not an estimate of recall on subtle regressions.

## Near-miss clean set (added after P0.5)

Eight more clean pairs, each a harmless change built to sit just under one detector threshold (`poc/fixtures/p0_5/near_miss.json`; `threshold` names it). The "sits under" column gives the margin measured on both engines. They are kept out of `pairs.json`, so every number above is unchanged. Same render contract, detector and false-positive rule as the clean pairs: a case is a false positive if any run has a new (type, selector) key. 8 pairs x 2 viewports x 5 runs, 160 renders per engine, all `ok` (`python -m p0_5.near_miss`, about 3.5 min; `poc/results/p0_5/near_miss/`).

| pair | sits under | Servo | Chromium |
|---|---|---|---|
| n01-card-nudge | misaligned: card 2 px lower, rule needs > 2 px | 0/2 | 0/2 |
| n02-hero-crop | aspect-ratio: about 4% off, rule needs > 5% | 0/2 | 0/2 |
| n03-title-tight | overlap: boxes overlap 1 px, rule needs >= 2 px | **1/2** (@1280, 5 of 5 runs) | 0/2 |
| n04-desc-fits | clipped-text: `overflow: hidden` on text that fits | 0/2 | 0/2 |
| n05-note-ribbon | occluded: a tint covers 2 of 5 test points | 0/2 | 0/2 |
| n06-promo-bleed | horizontal-overflow: banner widened to main's padding edge | 0/2 | 0/2 |
| n07-nav-extra | nav-wrap: one more link in a 272 px nav slot that wraps; the links span 266.5 px (Servo) / 268.3 px (Chromium), 5.5 / 3.7 px to spare at both viewports | 0/2 | 0/2 |
| n08-header-sticky | covered-by-fixed: sticky header over a title tucked 1 px under it, rule needs >= 2 px | 0/2 | 0/2 |
| **total** | | **1/16** | **0/16** |

**The one false positive is an engine difference of 1 px, not a flaky render.** The overlap check extends a box to its `scrollHeight` when that exceeds `clientHeight` by more than 1 px (`inkRect`). For the 26 px-high title at 1280x800, Servo reports `scrollHeight` 28 and Chromium 27 (at 390x844 both report 27). So on Servo the title's ink box reaches 2 px lower, the designed 1 px overlap becomes 3 px, and `overlap #inv-title` fires in every run. The title rects (x, y, width, height) match across engines to 0.025 px. The detector is not changed here: changing the rule would change the published P0.5 rule set, and that is the owner's call (open question 4).

## Open questions for the owner

Status after P0.6–P0.8 and the near-miss run. **Resolved** = closed by data or an earlier owner decision; **owner decision** = options and a recommendation, not decided here; **deferred** = not done, with the reason.

1. **Which determinism counts: resolved, within tolerance.**
   - The owner decided this after P0.5: deterministic means within the P0 diff tolerance (max 7/255 channel drift) with identical findings. P0.5 meets it, 168/168 on both engines.
   - Exact pixels are not a criterion. Servo was 159/168 and Chromium 167/168, and exact counts move by a few between runs of the same binary. `fixed200_end` was pixel-identical in 113 of 120 in the P0.6 reference and in 112 of 120 in PR #8's sequential re-run of the same binary configuration, while within-tolerance was 120/120 and the findings matched ([p0_8-x8-drift.md](p0_8-x8-drift.md), "Regression checks").
2. **The 200 ms teardown: resolved by P0.6.**
   - The owner chose `signal` teardown as the default, with a restart every 100 jobs ([p0_6-teardown.md](p0_6-teardown.md), "Decisions").
   - With that default, findings are identical to P0.5 (40 / 36 / 28, false positives 0/20, localization 38/40), and determinism is 120/120.
   - Job end is 906.6 ms median against 1090.8 ms for Chromium in the same run. P0.5 measured Servo at 1351 ms with the 200 ms teardown.
   - PR #8 re-ran it with the `load_failed` fix: 600/600 `ok`, findings unchanged. The speed comparison should use the P0.6 numbers, not the P0.5 timing above.
3. **Recall definition: owner decision.** The rule changes the score but not the engine comparison: Servo and Chromium tie under all three rules.

   | option | recall (both engines) | what it counts |
   |---|---|---|
   | A. lenient (current headline) | 40/40 | finding on the target, a descendant, or the related element of an overlap |
   | B. element or ancestor | 36/40 | drops b03 and b04, where the target is the other box of an overlap |
   | C. strict `#target` | 28/40 | also drops b10, b15, b16 and b20, where the finding lands on a child of the target (the outermost overflowing or covered element) |
   | D. redefine targets as leaf elements | not measured | needs new targets in `pairs.json` and a re-run (about 41 min) |

   **Recommendation: A as the headline, with B and C always shown beside it** (as the match-level table already does).
   - An overlap has two sides by construction, so B penalises the detector for picking the other one.
   - C penalises the detector for reporting the element a person would look at.
   - D would move the targets to wherever this detector reports, which fits the rule to the tool.
4. **Near-miss clean set: measured, see "Near-miss clean set" above.** Chromium had 0/16 false positives and Servo 1/16. The Servo one is a 1 px `scrollHeight` difference in the overlap check (n03@1280). On changes just under a threshold, the false-positive number holds on Chromium. On Servo it depends on a 1 px engine difference in text ink height.

   **Owner decision: should the overlap check stop extending boxes by sub-2 px text ink?** For example, extend only when `scrollHeight` exceeds `clientHeight` by more than 2 px.
   - It would remove this false positive.
   - It would change the detector rule behind the published numbers, so P0.5 would need a re-run (about 41 min) to show that recall stays at 40/40.
   - **Recommendation:** make the change and re-run, because a 1 px engine difference should not decide a finding. It is not done here.
5. **Localization below the fold: deferred.** The two misses have different causes, measured with the current viewport capture:
   - **b18@390 is below the fold.** The hit finding is at y = 925 in an 844 px viewport, and the in-viewport diff is at most 1/255 on Servo and 0 on Chromium.
   - **b01@1280 is not below the fold.** The widened banner changes 12,578 pixels inside the viewport (x 1159–1279) on both engines. But its tint differs from the page background by at most 14/255, under the 25/255 diff tolerance.

   One Chromium trial during review (`full_page=True`, viewport unchanged) counted both cases as localized, for different reasons. When the images differ in size, `diff_mask` in `p0_5/bench.py` pads the smaller one with black.
   - **b01@1280: padding only.** The page grows from 1280x800 to 1426x800. All 116,800 over-threshold pixels (146 px x 800 px) are in the padding band, none in the common area, and only the band meets the hit rect. The trial does not show a content difference for b01.
   - **b18@390: a real difference that full-page capture exposes.** The page is 390x2546 before and 390x2528 after. Of 110,780 over-threshold pixels, 103,760 are in the common area and 7,020 in the padding band (y >= 2528). The hit rect (y = 925, height 371) meets only common-area differences.

   Cropping both images to their common area, and full-page capture on Servo, were not tested.

   Reasons for deferring:
   - Full-page capture changes the capture contract on both engines. Servo's screenshot is viewport-only, so `servo-render` would need a resize-to-document step; Chromium's `full_page` works differently.
   - The detector's viewport-based checks (off-screen, hit tests) would change meaning.

   **Suggested cheaper path:** use the hit finding's own rect for localization when the diff is empty. Every hit has one.
6. **Timing setup: deferred.** The speed comparison that matters is now P0.6's default (906.6 ms vs 1090.8 ms, same run), not P0.5's.
   - Run-to-run noise on this machine is as large as the gap. PR #8's sequential re-run of the same `default` configuration gave 1014.7 ms against 906.6 ms, a 12% move. The Chromium–Servo gap is 20% in the default-config run and 12% in the P0.6 main study.
   - Separating engine speed from harness differences therefore needs interleaved, paired repetitions of three setups (current, matched settle, Chromium with software rendering) on a quiet machine, about 2–3 hours in total.
   - That is worth doing only if speed becomes the deciding factor. Detection quality does not depend on it.
