# P0.5 summary (generated)

Runs per case: 5. Environment: see run_meta.json.

## thresholds

| Metric (proposed threshold) | Threshold | Result | Met |
|---|---|---|---|
| Servo recall (of bugs Chromium detects) | >= 90% | 100% | yes |
| Servo false positives (of clean cases) | <= 10% | 0% | yes |
| Servo diff localizes the bug (of bug cases) | >= 90% | 95.0% | yes |
| Deterministic output after stabilization (both engines, P0 + P0.5 fixtures) | >= 100% | 97.0% | **no** |

## headline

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

## per_type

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

## match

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

## determinism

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

## ablation

| Engine | Page | `none` | `animations` | `transitions` | `waapi` | `css` | `full` |
|---|---|---|---|---|---|---|---|
| chromium | h02-iframes-animation@1280x800 | 3 | 1 | 3 | 1 | 1 | 1 |
| chromium | v01-board@1280x800 | 3 | 3 | 3 | 3 | 2 | 3 |
| servo | h02-iframes-animation@1280x800 | 10 | 10 | 10 | 10 | 10 | 1 |
| servo | v01-board@1280x800 | 1 | 1 | 1 | 1 | 1 | 1 |

Cells = distinct screenshots over the runs (1 = deterministic).
