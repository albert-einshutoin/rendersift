# P0.7 crash retry and the work directory

P0.7 follows the P0.6 open questions ([p0_6-teardown.md](p0_6-teardown.md), "Open questions for the owner"). It changes the harness only: `servo-render` is not changed or rebuilt, and no measurement was re-run. The defaults from P0.6 stay as they are: `signal` teardown, and a restart every 100 jobs.

## Decisions (owner, 2026-12-10)

| | Question (P0.6) | Owner's choice |
|---|---|---|
| Q1 | 8-parallel use | The pre-check runs **sequentially** by default. x8 parallelism is not used for now. The throughput phase (`tput`) still measures x4/x8, and it does not retry. |
| Q2 | A readiness fix for the x8 differences | Not now. It is out of scope while x8 is not used. |
| Q3 | Start-up crashes | Retry a job lost to a crash, on a fresh process (below). The root cause stayed an **open question** at P0.7 (later: likely cause and a mitigation, see [servo-start-crash.md](servo-start-crash.md)). |

## Crash retry: a mitigation, not a fix

**The retry does not fix the crash. It only hides its cost.** The root cause of the SIGSEGV was unknown at P0.7. A later investigation found a likely cause (a race between Servo's font enumeration and the first OpenGL context's one-time init; not proven) and added a mitigation in `servo-render` that cut crashes from 7/600 to 0/600 in our runs, see [servo-start-crash.md](servo-start-crash.md). The retry stays useful: the mitigation is not shown to remove the crash. It was seen only on the first job of a process, in Servo's font service at start-up. P0.6 crash-check counts over 200 starts per mode: `signal` 5/200, `deferred` 1/200, `fixed200` 0/200 (2/200 in an earlier partial run), `none` 0/200, `reuse` 0/200. The retry runs as the first job of a fresh process, which is exactly where the crash happens, so a retry can crash too.

What the sequential harness (`p0_6.run`, phases `seq` and `diag`) does now:

- **The process dies during a job** (a signal, an unexpected exit, or no answer within the job timeout x2 + 30 s, after which the harness kills it). The harness removes that process' temp directory, starts a fresh `servo-render` with the same arguments, and runs the **same job** again.
- **Retry limit:** `--max-retries N`, or the env var `RENDERSIFT_MAX_RETRIES`. The default is **1**. `0` gives the P0.6 behavior: record the crash and do not retry.
- **Out of retries:** the job is recorded with status `crash`. Its error gives the reason for every death (for example `servo-render died (signal SIGSEGV); stderr: …`, or `exit code N`, each with the last 5 stderr lines). The harness then starts a fresh process for the next job and the run goes on. No job is dropped. A replacement process that cannot start at all stops the run with an error.
- **Warmup:** the warmup job uses the same retry. If its retries run out, the harness logs it and the measured jobs go on, each with its own retries.
- **Where to see it:**
  - `jobs.csv` gets the columns `retries` (retries used by that job) and `crash_reason` (every death of that job, `||`-separated, absolute paths removed).
  - `renders.csv` `error` holds the reason when the job failed.
  - `summary.md` ("Sequential crashes") gives failed jobs, retries and jobs ok on retry per label.
  - `run_meta.json` records `max_retries` and `crash_retries` per label.
  - The log prints one `[p0_6] <label> job <id>: servo-render died (…); retry 1/1 on a fresh process` line per death.
- **Timing:** the restart and the retry are inside the job's `t_total_ms`, like a recycle restart. A retried job looks slow; it is not hidden from the timings.

Example:

```sh
RENDERSIFT_MAX_RETRIES=2 make p0_6-default                                 # env var
(cd poc/harness && uv run python -m p0_6.run --phases seq --max-retries 0)  # flag (wins over the env var)
```

## Work directory: large output off the repo

Per-job PNGs and detector JSON, the `analysis/` scratch, and every `servo-render` process' `TMPDIR` (Servo's HTTP cache and client storage) now go under **`RENDERSIFT_WORK_DIR`**:

```sh
export RENDERSIFT_WORK_DIR=/Volumes/<external-disk>/rendersift-work   # your own path; it is not committed
make p0_6-quick
```

- Layout: `$RENDERSIFT_WORK_DIR/runs/<run>/` for run output, `$RENDERSIFT_WORK_DIR/tmp/servo/` for process temp dirs. `P0_WORK_DIR` and `P0_SERVO_TMP` still override each one.
- **Unset:** the system temp dir (`<tmp>/rendersift`), and the run logs that the variable is unset. That is usually the internal disk, so set the variable for full runs.
- **Never in the repo:** every entry point that writes under the work dir (`p0.run`, `p0_5.run`, `p0_6.run`, `p0_6.crashes`) checks it first, before it creates anything, and stops with an error when it resolves inside the repo tree. The check is one shared function, `p0.run_work_dir`. `ServoEngine` checks its temp root the same way.
- **Clean-up:** every `servo-render` process' temp dir is removed once the process has exited, whether it closed normally, was recycled, crashed, or was killed after a timeout. The 10 GiB free-space check still applies to `/` and to the temp root.
- **Committed results:** `run_meta.json` records the work dir as `$RENDERSIFT_WORK_DIR/runs/<run>`, never as an absolute path. Committed P0/P0.5/P0.6 results still say `$P0_CACHE/runs/<run>`. The analysis reads that label (P0: `work_dir` in `environment.json`; P0.5/P0.6: `work_dir` in `run_meta.json`) and resolves either prefix, so re-analysis finds the old PNGs under `$P0_CACHE` without extra settings. A run written with `P0_WORK_DIR` outside both roots records `<outside repo>/<run>`. That label cannot be resolved, so the analysis looks under the configured `P0_WORK_DIR` (`<P0_WORK_DIR>/<run>`); re-analyse with the same `P0_WORK_DIR`. P0 also uses `<work dir>/runs/<run_id>` when no label is recorded, and `P0_RUN_DIR` still overrides everything for P0.
- **Not moved:** `$P0_CACHE` (default `<repo>/.p0-cache`, git-ignored) still holds the Servo build (`target/`) and the Playwright browsers. Those are build state, not measurement output. Small result files (`poc/results/`) stay where they were.

## Test

The crash test needs no Servo build. A stub engine ([`poc/harness/tests/stub_servo_render.py`](../poc/harness/tests/stub_servo_render.py)) speaks the `servo-render` protocol. It dies with SIGSEGV on a chosen job id for a chosen number of attempts, set by `RENDERSIFT_STUB_CRASH=<job id>:<times>`. The hook is off unless that variable is set. The real `servo-render` has no crash hook.

```sh
cd poc/harness && uv run python -m unittest discover -s tests -v
```

It covers:

- a crash followed by a successful retry: the job is `ok` with `retries=1`;
- a crash followed by a second crash: the job is `crash` with both reasons and `retries=1`, and the later jobs still run;
- `--max-retries 0`;
- a warmup crash;
- no temp dir left after any of these;
- an error while recording a job after a successful retry (ENOSPC): the replacement process is still closed and its temp dir removed;
- each entry point refusing a work dir inside the repo without creating it;
- P0 re-analysis finding the committed run's PNGs under its recorded `$P0_CACHE` label;
- P0, P0.5 and P0.6 re-analysis finding a run written with `P0_WORK_DIR` outside both roots;
- the work-dir guard and the path labels.

## Not done here

- The root cause of the SIGSEGV is not investigated here (see [servo-start-crash.md](servo-start-crash.md) for the later investigation; the cause is still a hypothesis).
- No retry in the x4/x8 throughput phase.
- No readiness fix.
- No new measurement run. The committed P0.6 summaries were made before the `retries` column existed, and they read as 0 retries.
