# P0.8 Servo findings under 8-parallel load

P0.6 found that under 8 parallel `servo-render` processes a few renders get other (type, selector) findings than every sequential run of the same mode, in most modes including the 200 ms baseline ([p0_6-teardown.md](p0_6-teardown.md), "Parallel load"). The cause was left open. P0.8 finds it and fixes it in `servo-render` and the harness, with the default configuration (`signal` teardown, restart every 100 jobs).

**Result in one line:** the drift comes from failed network loads, not from readiness. Under x8 the fixture server gets bursts of more than 128 simultaneous TCP connects. The macOS kernel caps every listen backlog at `kern.ipc.somaxconn` = 128 and resets the overflow. Servo does not retry a failed connect, so a font, script or data request is lost, yet the page still reaches `load` and usually the ready marker. It is captured as `ok`, with a fallback font, an empty app or an error page. `servo-render` now catches Servo's own "network error" warnings per job and reports such a job as `load_failed` instead of `ok`. The harness renders a `load_failed` job again, up to 3 times. With that, x1, x4 and x8 have 0 missing and 0 added finding keys against the sequential runs in 5 of 5 reps each. Before the fix, x8 drifted in 3 of 5 reps. x8 throughput is stable at about 800 renders/min; before, the reps were bimodal (median 404).

## Reproduce

```
cd poc/harness
uv run python -m p0_8.run --levels 1,4,8 --reps 5 --tag after     # drift + timing, 7 min; results -> poc/results/p0_8/after
uv run python -m p0_8.run --levels 8 --reps 5 --tag no_retry --no-load-retry   # the fixed binary, no re-render
uv run python -m p0_8.burst                                        # Servo-free backlog reproducer, a few seconds
```

`p0_8.run` sends the 120 P0.5 pair renders through N `servo-render` processes (default arguments) pulling from one queue, as in P0.6's throughput phase. It compares every render's (type, selector) keys with the committed sequential reference, `poc/results/p0_6/default_recycle` (5 runs, `default` label). **missing** means a key that every sequential run found and this render lacks. **added** means a key that no sequential run found. The comparison rules, detectors and thresholds are unchanged. Every render the detector probed is compared, including `load_failed` ones. `before` used the `main` binary (7148220); `after` and `no_retry` used this branch's binary. All runs were on the same machine as P0.6 (Apple M4), on 2026-12-12.

## Root cause

1. **Every drifted render had a failed load.** In the `no_retry` run, retries are off and `load_failed` renders are still compared. All 6 drifted renders were `load_failed`; 0 of the 460 `ok` renders drifted. The 6 reproduce every P0.6 drift shape (`poc/results/p0_8/no_retry/renders.csv`):

   | render | net errors | elements | missing / added | P0.6 shape |
   |---|---|---|---|---|
   | b02-table-overflow@1280x800/after (3 reps) | 45, 1, 9 | 38, 10, 38 | 2 / 0 | the 2 overflow keys lost; in 2 of the 3 reps with all 38 elements (font fallback), in the third with only 10 |
   | b02-table-overflow@390x844/after | 24 | 10 | 10 / 0 | the React app got no data |
   | b17-card-misaligned@390x844/before | 45 | 19 | 0 / 1 | the one *added* `horizontal-overflow` |
   | b15-menu-zindex@390x844/before | 1 | 1 | 6 / 0 | marker never seen, error page |

2. **The errors are connect resets on the fixture port.** A diagnostic build logged Servo's `net` warnings to stderr. In 6 x8 reps it saw 2051 `ConnectError("tcp connect error", 127.0.0.1:<fixture port>, ConnectionReset)` (errno 54), 901 `SendRequest ... ConnectionReset` and 23 `BodyWrite ... BrokenPipe` (errno 32). They came in bursts of about 250 per second, mostly as a rep starts and 8 processes load pages at once. In the `after` run, the sample error kept for each retried render is one of those three kinds every time: 55, 12 and 2 renders. No page or console error was recorded on any drifted render.
3. **The kernel resets connects beyond a backlog of 128.** The fixture server (`p0.server`) asks for a backlog of 1024, but macOS caps it at `kern.ipc.somaxconn` = 128. A page makes about 55 requests, and Servo opens a new connection for each concurrent subresource. `p0_8.burst` connects N clients at once to a server built like the fixture server: 64 and 128 give no errors; for 200 and 400 only about 130 succeed and the rest fail with ECONNRESET or EPIPE (one run: 200 gives 131 ok, 18 ECONNRESET, 51 EPIPE; 400 gives 130 ok, 188 ECONNRESET, 82 EPIPE; the split varies by run). A tighter accept loop still capped at about 131. The `netstat -s` "listen queue overflow" counter stayed at 0 throughout, so it does not show this.
4. **Servo does not retry.** Servo 0.8.0's HTTP loader reports the error, `warn!("network error: ...")` in `net::http_loader`, and fails that fetch. hyper retries only requests canceled on a reused connection, not a failed new connect. A missing font falls back without an error, and a failed `fetch()` in the fixture app leaves it empty. The page still fires `load` and, in most cases, sets the ready marker.

**Ruled out:**
- *Readiness timing:* drifted renders had the marker seen at normal times (136–314 ms).
- *TIME_WAIT exhaustion:* about 16k sockets in TIME_WAIT, but 24k connects without a burst gave 0 errors.
- *HTTP/1.1 keep-alive in the fixture server:* still 1701 connect resets per 6 reps, so not kept.
- *A faster accept loop:* the kernel caps it, not the server.
- Raising `kern.ipc.somaxconn` is a machine setting, so it is out of scope.

## Fix

- **`servo-render`** (`poc/servo-render/src/net_errors.rs`):
  - A `log::Log` logger keeps every Warn-or-higher record from a `net*` target whose message starts with "network error", except `Canceled`, which Servo uses for loads aborted on teardown or navigation.
  - It is reset when a job starts and read after the capture. Every error is reported in `net_error_count` and up to 8 `net_errors` messages in the result line.
  - An otherwise `ok` job ends as `load_failed` if any error was on the page's own origin or on an unknown URL. Errors proven to be on another origin only add a warning; see [Third-party load failures](#third-party-load-failures). (As first merged, in #8, any error made the job `load_failed`.)
  - Nothing else is logged; before this there was no logger at all.
  - One page loads at a time per process, so the errors belong to that job.
- **Harness** (`p0.servo.render_until_loaded`):
  - A `load_failed` job is rendered again on the same process after 0.25 s, 0.5 s, then 0.75 s, up to 3 times. An `ok` job with third-party warnings is rendered again once.
  - The result keeps the status of the last try, so a page that keeps failing stays `load_failed` and is counted as failed, not as ok.
  - Used by the P0.6 sequential path (`ModeBench._render_retrying`, which adds a `load_retries` column to `jobs.csv`), the P0.6 throughput workers and `p0_8.run`.
  - Crash retries (P0.7) are unchanged. The P0 and P0.5 harnesses call `eng.render` directly and do not retry: in those runs a lost same-origin load now shows up as `load_failed`.

## Drift: before / after (missing / added keys per rep; 120 renders per rep)

| level | before (main binary) | after (this branch) | after: load retries per rep |
|---|---|---|---|
| x1 | 0/0, 0/0, 0/0, 0/0, 0/0 | 0/0, 0/0, 0/0, 0/0, 0/0 | 0, 0, 0, 0, 0 |
| x4 | 0/0, 0/0, 0/0, 0/0, 0/0 | 0/0, 0/0, 0/0, 0/0, 0/0 | 2, 2, 2, 2, 3 |
| x8 | **11/0, 12/0, 12/0**, 0/0, 0/0 | 0/0, 0/0, 0/0, 0/0, 0/0 | 10, 14, 13, 13, 13 |

- **before, x8:** the drifted renders per rep were 2, 2, 2, 0, 0. In each of those 3 reps one render never saw the marker and waited the full 15 s (b17, b13, c05); those are the slow reps in the timing table. The missing keys come from b02 (10 per rep at 390x844, plus 2 at 1280x800 in reps 1 and 2), except one in rep 0: `misaligned:#card-2` from `b17-card-misaligned@390x844/after`, the render that never saw the marker.
- **after:** 0 renders were not ok and 0 missed the marker. No retry needed more than 2 extra tries.
- **x4:** also loses loads (2–3 renders per rep). It drifted in none of these 5 reps, nor in P0.6's x4 runs.

## Timing (120 renders per rep, 5 reps; median, with min–max)

| level | before: wall s | before: renders/min | after: wall s | after: renders/min | peak RSS before / after |
|---|---|---|---|---|---|
| x1 | 57.94 (57.80–61.98) | 124.3 (116.2–124.6) | 57.33 (56.94–57.59) | 125.6 (125.0–126.4) | 208 / 211 MiB |
| x4 | 14.59 (14.54–15.10) | 493.5 (476.9–495.3) | 15.00 (14.98–15.02) | 480.0 (479.5–480.7) | 590 / 588 MiB |
| x8 | 17.82 (7.67–20.76) | 404.0 (346.9–938.2) | 9.02 (8.79–9.18) | 798.0 (784.3–819.1) | 1038 / 1049 MiB |

- **x8 before was bimodal**, as in P0.6. The slow reps are the ones where a page lost its load and waited the full 15 s for a marker that never came. After the fix those 15 s waits are gone. The extra renders cost about 1 s per rep compared with the fast "before" reps, which ran at about 935/min.
- **x4 is 2.7% slower** (493.5 to 480.0 renders/min) because of the retries and their pauses.

## Regression checks

| check | result |
|---|---|
| Sequential findings and determinism, `default` + `fixed200` (`p0_6.run --phases seq --modes fixed200,default`, this branch's binary; exit 0) | Same as `default_recycle` in every findings column: detection 40 / 36 / 28 of 40, false positives 0/20, 38/40, determinism 120/120 (111 pixel-identical) for `default`; no crash; 600/600 jobs `ok`, and restarts fell exactly every 100 jobs, so no job was re-rendered |
| Crash rate, `p0_6.crashes --modes signal --starts 600` (exit 0) | 0 crashes in 600 starts (PR #7: 0/600). `job_statuses` is `ok ok ok` on all 600 rows, so no job, warmup included, was `load_failed` |
| `make test` (exit 0) | 18 tests OK: 13 existing + 5 new in `tests/test_load_retry.py` |
| `cargo test --release` in `poc/servo-render` (exit 0) | 6 passed: 2 existing + 4 for the log filter and its per-job buffer |

- **Exact-pixel counts vary:** the pixel-identical counts in parentheses (111 here) change by a few between runs of the same binary. Determinism is judged within the 7/255 tolerance, as in P0.6, so they are not part of the pass criteria.
- **Sequential timing, not part of the bar:** the `default` job end median was 1014.7 ms against 906.6 ms in `default_recycle`, while `fixed200` in the same run moved by only 1.4% (1341.4 vs 1322.7 ms). The paired x1 comparison above, with the same harness and the two binaries back to back, shows no slowdown (57.94 to 57.33 s per 120 renders), so this is attributed to machine state; it was not re-run.
- **Crash-check job counts:** before this PR, `p0_6.crashes` counted the warmup job in `jobs_ok` without reading its status, and stopped a start at the first non-ok pair job. It now counts `jobs_ok` from each answered job's status, records them in a new `job_statuses` column and runs every job; `status` stays the process outcome (the crash metric). The crash counts in the published P0.6 CSV (994 `ok` with `jobs_ok = 3`, 6 `crash` with `jobs_ok = 0`) are unaffected. Its `jobs_ok` values are an upper bound: the old code did not read the warmup status, so whether all three jobs of an old row were `ok` cannot be re-derived. New rows carry `job_statuses`.
- **Restart timing, pre-existing:** the restart now comes after job 100 rather than 101. P0.7's `_render_retrying` counts the warmup job, and the reference predates P0.7. It is not changed here.

## Tradeoffs and limits

- **It removes the symptom per render, not the burst.** Under heavier load (more processes, more requests per page) a page could fail 4 times in a row. It then stays `load_failed`, visible and counted, never a silent `ok`. In these runs no render needed more than 2 extra tries.
- **It depends on a Servo log line.** If a later Servo release rewords or removes `"network error"` in `net::http_loader`, detection goes silent and `p0_8.run --no-load-retry` would show drift again. The unit tests pin the filter, not Servo's wording; re-check after a Servo bump.
- **Only same-origin network errors fail the page.** A failed load on another origin is a warning, not `load_failed`, unless it is the page's own document; see [Third-party load failures](#third-party-load-failures) below.
- **Safe parallelism.** With the fix, x8 had 0 drift in 5 of 5 reps. Without it, x4 lost loads but did not drift in these runs, and x8 did.

## Third-party load failures

Decided after this PR: a network-level load failure on another origin than the page under test does not fail the job. servo-render keeps inspecting the page and lists the failed URLs in a new optional result field. The page's own document is the exception: when it fails to load, on any origin, the job is `load_failed` (see [the page's own document](#the-pages-own-document)).

| failures in the job | `status` | `third_party_load_warnings` | harness |
|---|---|---|---|
| none | unchanged | absent | unchanged |
| third-party only | `ok` (if nothing else failed) | failed URLs, deduplicated | one re-render; the last try is used whole |
| any same-origin (or unknown URL) | `load_failed`, as before | the third-party part, if any | re-rendered up to 3 times, as before |
| the page's own document (the capture shows Servo's error page), whatever failed and on any origin | `load_failed` | absent (the failed loads were the document's) | re-rendered up to 3 times |

### Sample: a third-party DNS failure

A real result, not edited, for a page served from a local server that loads a stylesheet and an image from `https://third-party.invalid/`. That origin is synthetic: `.invalid` never resolves, so both loads fail with a DNS error. The binary was built from bd5c674 (PR #10 before squash). Its `poc/servo-render` code differs from 9f59ed6 only in one doc comment in `net_errors.rs`. The line was printed by a small script that called `render_until_loaded`, so it is the servo-render result line plus the four harness fields (`load_retries`, `third_party_retries`, `net_errors_retried`, `net_error_retried_sample`). The script dropped `probe_result`, which is unused for this job. The first try also had the warnings, so the harness re-rendered once (`third_party_retries` 1), and this is the second try.

```json
{"id": "/third_party.html", "status": "ok", "error": null, "t_native_ms": null, "t_settled_ms": null, "t_load_ms": 31.919749999999997, "t_marker_ms": null, "t_probe_ms": null, "stabilize_error": null, "marker_at_native": null, "marker_seen": false, "load_complete": true, "console_errors": [], "page_errors": [], "teardown_ms": 201.291125, "teardown_signal": null, "docs_at_start": null, "t_job_ms": 242.824042, "net_error_count": 2, "net_errors": ["network error: hyper_util::client::legacy::Error(Connect, ProxyError(HttpError(ConnectError(\"dns error\", Custom { kind: Uncategorized, error: \"failed to lookup address information: nodename nor servname provided, or not known\" }))))", "network error: hyper_util::client::legacy::Error(Connect, ProxyError(HttpError(ConnectError(\"dns error\", Custom { kind: Uncategorized, error: \"failed to lookup address information: nodename nor servname provided, or not known\" }))))"], "third_party_load_warnings": ["https://third-party.invalid/x.css", "https://third-party.invalid/a.png"], "load_retries": 0, "third_party_retries": 1, "net_errors_retried": 2, "net_error_retried_sample": "network error: hyper_util::client::legacy::Error(Connect, ProxyError(HttpError(ConnectError(\"dns error\", Custom { kind: Uncategorized, error: \"failed to lookup address information: nodename nor servname provided, or not known\" }))))"}
```

### Compatibility

This changes existing fields, not only adds new ones. For the same input, compared with the behavior merged in #8 ("old"). servo-render fields are per render; harness fields are on the result `render_until_loaded` returns, which is the last try, whole.

**servo-render result line (one render).** The split runs only after a successful capture: a render that fails earlier (timeout, crash, capture error) keeps that status and error, and its network errors are not counted or split, as before.

| field | input (failures in this render) | old value | new value |
|---|---|---|---|
| `status` | only third-party | `load_failed` | `ok` |
| `error` | only third-party | `"N subresource load(s) failed at the network level"` | `null` (the key is still printed) |
| `error` | S same-origin/unknown + T third-party, S > 0, T > 0 | `"S+T subresource load(s) failed at the network level"` | `"S subresource load(s) failed at the network level (+T third-party, see third_party_load_warnings)"` |
| `status`, `error` | only same-origin or unknown-URL subresources (the page itself loaded) | `load_failed`, `"N subresource load(s) …"` | unchanged |
| `status`, `error`, `third_party_load_warnings` | the page's own document failed: the capture shows Servo's error page (job URL, a redirect hop on any origin, an HSTS upgrade, a later client-side navigation) | `load_failed`, `"N subresource load(s) …"`; but `ok` if no network error was logged. #10 as first merged gave `ok` and listed the failed hop as a third-party warning when it was on another origin | `load_failed`, `"the page's document failed to load; Servo showed its error page: <its text>"` (e.g. `Could not load the requested page: client error (Connect)`), no warnings |
| `net_error_count`, `net_errors` | any | every network error | unchanged (every error, any origin), but now also on `ok` results |
| `third_party_load_warnings` (new) | at least one third-party | absent | deduplicated failed URLs; the key is omitted when empty |

**Harness (`render_until_loaded`, one job).** Each row is a sequence of tries: *T* = only third-party failures, *S* = same-origin or unknown-URL failure (alone or with third-party), *clean* = no failure. Old: every *T* and *S* was `load_failed`, re-rendered up to 3 times (4 tries max). New: *S* is re-rendered up to 3 times as before, and an `ok` result with warnings is re-rendered once more; the two budgets are separate, so a job gets at most 5 tries.

| tries | old: tries, `load_retries`, final `status` | new: tries, `load_retries`, `third_party_retries`, final `status` |
|---|---|---|
| clean | 1, 0, `ok` | 1, 0, 0, `ok` |
| S, S, S, S | 4, 3, `load_failed` | unchanged; `third_party_retries` 0 |
| T, T, … | 4, 3, `load_failed` | 2, 0, 1, `ok` + warnings |
| T, clean | 2, 1, `ok` | 2, 0, 1, `ok` (no warnings key, but `third_party_retries` is 1) |
| T, S, S, S, S | 4, 3, `load_failed` (4th try is S) | 5, 3, 1, `load_failed` (one more try than old) |
| S, T, clean | 3, 2, `ok` | 3, 1, 1, `ok` |
| S, T, T, … | 4, 3, `load_failed` | 3, 1, 1, `ok` + warnings |

- `net_errors_retried` is the sum of `net_error_count` over the discarded tries, and `net_error_retried_sample` the first message of the first discarded try that has one. Both now include discarded `ok`-with-warning tries. Example: in *T, S, S, S, S* with one error per try it goes from 3 to 4 errors discarded (old discarded the first 3 of 4 tries, new the first 4 of 5). In *T, T, …* with 2 errors per try it goes from 6 to 2. In *S, T, clean* the count is the same (both discard S and T).
- The extra try in *T, S, …* is intended: the third-party retry is spent before the same-origin failure appears, and the same-origin failure then gets the same 3 re-renders it gets when it comes first. A job is never re-rendered more than 4 times (5 tries).

**Derived counts and files.**

| where | input | old | new |
|---|---|---|---|
| `p0_6` `jobs.csv` | any | ends at `load_retries` | `third_party_retries` appended; the restart counter counts every try, third-party re-renders included |
| `p0_6` `tput_renders.csv` `status` / `error`, throughput `failures` | final try only third-party | `load_failed`, counted as a failure, no PNG | `ok`, `error` empty, `png` / `png_sha` filled, not a failure (no column change) |
| `p0_8` `renders.csv` / `levels.csv` | any | | `third_party_retries`, `third_party_load_warnings` / `third_party_warned` appended; existing columns and order unchanged |
| P0, P0.5, near-miss (call `eng.render` directly, no retries) | only third-party | not `ok` | `ok` |

Unchanged: jobs with no network error whose document loaded print the same result line, and give the same harness fields plus `third_party_retries` 0; a job whose every try has a same-origin or unknown-URL failure keeps `load_failed` with 3 re-renders; crash retries; the P0.8 fixtures (all on the page's origin) behave the same. There is no flag to restore the old status for third-party failures.

**What "same origin" means.**

- Origin = scheme + host + port (`url::Url::origin`), with default ports filled in: `http://a.test` and `http://a.test:80` are the same origin; `https://a.test`, `http://a.test:8080` and `http://cdn.a.test` (a subdomain) are each a different origin.
- **Redirects:** the page's origins are the job URL's origin plus the final document URL's origin (after a document redirect). A failed subresource is judged by the URL of the hop that failed, so a same-origin URL that redirects to a dead CDN is a third-party failure, and a CDN URL that redirects back to the page's origin and fails there is same-origin.
- **The page's own document** is judged separately, below.
- **`data:`, `blob:`, `file:`, other non-http(s)/ws(s) URLs, and failures whose URL is unknown** count as same-origin. They stay `load_failed`, so the split can only turn a job `ok` when every failure is proven third-party.

<a id="the-pages-own-document"></a>**The page's own document.** When Servo 0.8.0 cannot load a navigation's document (a network error on the job URL, on any redirect hop, after an HSTS `http` → `https` upgrade, or on a client-side navigation such as `location.replace` or a meta refresh), it does not fail the navigation: it shows its own error page (`neterror.html`, or `badcert.html` / `crash.html`) with the WebView URL left at the navigation's URL. The network log cannot tell that failed fetch from a subresource (Servo continues a redirect in a new fetch task), and Servo's request hook cannot either (it reports the first hop's URL, and an iframe's own navigation looks like a main-frame document request). So servo-render asks the top-level document itself, with one script (Servo runs embedder scripts in the top-level browsing context, never in an iframe). It is Servo's error page when both hold:

- its origin is opaque (`document.domain` is empty): Servo makes the error document's origin opaque. So are a page served with CSP `sandbox`, a `file:` page and a `data:` URL, so the origin alone is not enough;
- it is one of Servo's templates, element for element: `neterror.html` (title `Error loading page`, only `html head title body p`, text `Could not load the requested page: …`), `badcert.html` (title `Certificate error`, `p`, `button#leave` "Go back (recommended)", `button#allow` "Allow certificate temporarily", `div#bytes`, `script`) or `crash.html` (no title, `p` "Servo crashed!", `button` "Reload", `pre` `plaintext` with the details). A page that only shares a title or a first line with a template is a page.

Then the job is `load_failed` with the page's text in `error`, whatever the network log says, and no third-party warnings. Otherwise the page loaded and its failed loads are split by origin as above, with the WebView URL at the end of the capture as the final document URL. A healthy page is therefore never failed by an iframe that navigates or redirects, or by a URL that ends back at the job URL (a redirect round trip, `history.replaceState`).

**When the check runs.** With a settled capture: once the ready marker is seen (or the marker wait ends), before `stabilize_js`, the settle wait and `probe_js`, so caller scripts cannot change what it reads. The script also marks that document with a random property, new for each check, and servo-render counts the top-level documents Servo starts (`LoadStatus::Started`, which the script thread sends for a new top-level document its loaders initialize: a fetched page, a `javascript:` URL result, `about:blank`; never for an iframe, a 204, a download, `document.open()` or `history.pushState`, and, as observed with 0.8.0, not for Servo's error page, a missing `file:` page's included; a `file:` page that loads reports it like any other). A document sends it before it runs any script, so such a document shown after the check was counted first. After each settled screenshot servo-render reads the mark again. Mark present and no start since the check: the screenshot shows the checked document. Mark gone and a start since the check: a new document committed, so servo-render checks the shown document and takes the screenshot again, up to 3 captures, and the job is `error` if that happened during each of them. Mark present but a start since the check: the mark does not prove the document by itself, because page code can read its key and copy it to the next document; servo-render checks the shown document and retakes the same way, but after the third capture it keeps the PNG with a `document_check_warnings` entry (a marked document runs page code, so it is not Servo's error page). Mark gone (or unreadable) and no start: page code on the checked document did that (delete the mark, `document.open()`, or an iframe, form post or `location.replace` that never replaced the top-level document), or a document that reports no start replaced it (Servo's error page). servo-render checks the shown document again without a retake; if it is Servo's error page it retakes as above, otherwise the job keeps that PNG with a `document_check_warnings` entry saying the document could not be confirmed. Residuals: Servo drops a status equal to the last one it reported, so a second document that starts before the first reports `Complete` is not counted; its mark check still applies. A history traversal back to a document Servo kept alive starts nothing either, so it shows up only as a missing mark (the PNG is kept with the warning; it is not Servo's error page). A page that starts a new top-level document during every capture gets 3 captures and the error. So the status and the settled PNG describe the same document. If `probe_js` then fails on Servo's error page, the job stays `load_failed` and the failure goes to `page_errors`; on a page it is `error` as before. With only a native PNG the check runs right after the native screenshot (or the load) and nothing is retaken, because a retake would change the cold-capture timing this mode measures. Known limit: status and PNG can then describe different moments, in two ways. A client-side navigation that has still not committed at the post-capture check (e.g. `setTimeout(() => location.replace(…), 50)`) is not seen: the job is `ok` with the PNG of the page before it, or, if that navigation's fetch already failed on the page's own origin, `load_failed` from the network log while the PNG still shows the page before it. And a navigation that commits between the native screenshot and the check is seen by the check: if its fetch failed on any origin (e.g. a redirect to a closed port), the check finds Servo's error page and the job is `load_failed` ("the page's document failed to load; Servo showed its error page") while the PNG still shows the page before it.

**A reused WebView (`--teardown=reuse`).** Servo ignores `WebView::load` while the previous page has a navigation pending, and the previous page keeps running script until it is replaced: it can request more navigations, post a form to the next job's URL, push a history entry with that URL, move to a fragment or commit an iframe. None of that can be told from the next job's document by URL. So each reused job holds a claim on the view and clears it first: servo-render denies every page navigation request and loads a `data:` document whose URL is new for each job (the barrier), issuing that load again every 100 ms until the session history's current entry is the barrier. Servo takes the barrier load only once no navigation is pending, and showing it replaces the previous page, so nothing the previous job's page caused can request, start or show a top-level document after it. Then servo-render has the barrier replace itself with the job URL (`location.replace`, run by servo-render in the barrier, which has no script of its own; the one navigation request the claim allows), so the barrier leaves no session history entry: the job's page sees the same `history.length` as before the barrier existed, and its own `history.back()` never lands on the barrier (it can still reach the previous job's page, as on main). An embedder load would push the barrier's entry instead. servo-render issues that replacement again every 100 ms until Servo requests the job URL as a top-level document (fragment ignored, an HSTS `http` → `https` upgrade allowed; an `about:` URL needs no fetch, so issuing it once counts) and waits until that document is shown: a session history change whose current entry is the job URL (Servo's error page keeps the URL it was asked to load), or any change once the job's document has started (after a redirect the entry has the final URL). Until the job's document starts, load events and console errors are not counted for the job. The whole wait is bounded by the job's timeout, not by the 100 ms period: a job whose barrier is never shown (the previous page's navigation stays pending), whose URL Servo never requests, or whose document is requested but never shown (the job URL answers 204 or a download) ends with a timeout error naming which of the three it was, and the view is rebuilt for the next job. If the shown document at the end of the capture is still the job's barrier, the job is `error`, never `ok`. Each reused job pays for the barrier document (about 10 ms locally). Residuals: a fetch the previous page started (not a navigation) can still fail after the barrier and be counted as the job's network error, as on main; the job's own document can still navigate during the capture, which the mark check handles as above.

**Page code cannot fail a page.** The script runs in the page's own JavaScript realm, so page code could replace what it calls. It returns only plain strings (no `JSON.stringify`, no `toJSON`), reads `document.domain` through the built-in getter on `Document.prototype` (an own-property override on `document` has no effect), and returns at once on a page with a non-opaque origin. If the script throws, times out or returns something else, the document counts as a page and the reason is listed in `document_check_warnings`: Servo's templates run no page code, so on a real error page only a caller script could break the check. Residual: a page that replaces the built-in getter or `Object.getOwnPropertyDescriptor`, and a sandboxed, `file:` or `data:` page that rebuilds a template element for element, would be read as Servo's error page; both need a page built to do so. These rules are Servo 0.8.0 facts: after a Servo bump, re-run the live cases in the #15 evidence. Found by the reviews of #10 and #15.

**How a failure gets its URL.** Servo's `network error` line has no URL. Servo runs each fetch in its own tokio task and logs `"<METHOD> request for <url>"` (info, `net::http_loader`) at the start of each network hop: the first request, each redirect hop and each CORS preflight. servo-render's logger keeps one "current hop URL" per tokio task ID and fails closed:

- A request line sets the task's hop URL. The method is any RFC 9110 token, so extension methods such as `X-CUSTOM` parse too, and the URL must be non-empty with no whitespace.
- Any other `net::http_loader` line the logger sees from that task clears the hop URL to unknown: an Info line that is not a parsed request (a response line, a request line that does not parse) or a Warn/Error line that is not a network error. The logger enables Info only for `net::http_loader` and Warn/Error for `net*`; Debug and Trace are off, so they never set or clear a hop.
- A network error takes the task's hop URL and clears it. An error logged outside a tokio task or outside `net::http_loader` has no URL.

So a failure is third-party only if the line just before it on the same task was a parsed request for a third-party URL. Anything else (no line, a stale hop, a parse miss) is unknown and counts as same-origin. Like the `network error` line itself, this depends on Servo's log wording and task-per-fetch; the unit tests pin the parser, not Servo. If the request line disappeared or changed shape, every failure would have no URL and the behavior would fall back to the pre-split one (all `load_failed`), not to silent `ok`.

**Retry policy: one re-render, then warn.** An `ok` job with third-party warnings is rendered once more, and the harness uses the last try whole (status, error, findings, PNG, warnings), as with every retry. The second try can therefore come back plain `ok` (transient reset), `ok` with warnings (kept), or `load_failed` (then the `load_failed` retries take over, up to 3; see the *T, S, …* row above for the extra try). One retry clears a transient reset (no P0.8 render needed more than 2 tries); a persistent outage (DNS failure, dead host) fails every try, and more tries would only cost time.

**Checks.** `p0_8.run --levels 1,4,8 --reps 5` with this change: 0 missing / 0 added keys in all 5 reps at every level, 0 `not_ok`, 0 `load_failed` and 0 `third_party_warned` (the fixtures are all on the page's origin); same-origin re-renders per rep were 3–4 at x4 and 9–20 at x8 (measured at bd5c674, 5 reps, before the document check above was added and not re-measured since; 10–14 at x8 in the `after` run above). With the real binary on a local page, a load from `https://third-party.invalid/` gave `ok` + warning, a reset on the page's own server gave `load_failed` with 3 re-renders, and both together gave `load_failed` with the third-party URL listed.
