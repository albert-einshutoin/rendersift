# servo-render start-up SIGSEGV: likely cause and a mitigation

P0.6 found that `servo-render` sometimes dies with SIGSEGV on the first job of a process, in Servo's font service ([p0_6-teardown.md](p0_6-teardown.md), "Crash check"). P0.7 added a retry and left the cause open ([p0_7-crash-retry.md](p0_7-crash-retry.md)). This note gives the most likely cause and adds a mitigation in `servo-render`.

**Result in one line (hypothesis + mitigation):** the likely cause is a race between font enumeration and OpenGL's one-time init. In all 10 crash reports, Servo's `SystemFontService` thread crashes in CoreFoundation (`-[__NSDictionaryM objectForKey:]`, under `CTFontManagerCopyAvailableFontFamilyNames`) while the main thread is creating the first job's OpenGL context (`create_context_descriptor` / `CGLChoosePixelFormat`). Both paths go through CoreFoundation bundle/info-dictionary code, but the reports do **not** show that they touch the same dictionary, nor which thread writes or in what order; that part is not established. The crashing frames are in Apple's frameworks. Our code sets up the overlap: `servo-render` says `ready` right after `ServoBuilder::build` starts the font thread, and the harness sends the first job at once. The mitigation creates one throwaway 1x1 GL context **before** `ServoBuilder::build`, so, when that warm-up succeeds, the GL one-time init no longer overlaps font enumeration. If the warm-up fails it is only logged and start-up continues, with no protection. Measured with `signal` teardown: 7/600 SIGSEGV before, 0/600 after (Fisher's exact, two-sided p = 0.0154). An independent 300 + 300 rerun (separate verification) saw 0 crashes in **both** arms, so pooled it is 7/900 vs 0/900 (p = 0.0154).

## Crash rate

`python -m p0_6.crashes --modes signal`, one process at a time (no parallelism). Each start runs the warmup plus 2 pair jobs. Same machine as P0.6 (Apple M4), 2026-12-12.

| binary | starts | ok | SIGSEGV | rate (Wilson 95%) | crashed at |
|---|---:|---:|---:|---|---|
| before, P0.6 build | 200 | 197 | 3 | 1.5% (0.51–4.32%) | first job (`jobs_ok = 0`) |
| before, `main` (7a8cf63) | 600 | 593 | 7 | 1.17% (0.57–2.39%) | first job (`jobs_ok = 0`) |
| after, `warm_up_gl` | 600 | 600 | 0 | 0% (0–0.64%) | – |

- "before (P0.6 build)" is the `servo-render` built for P0.6. Its source differs from `main` only in the default `--teardown`, which the harness sets explicitly.
- "before" and "after" were built from the same tree with the same toolchain; the only difference is the warm-up call.
- The "before, `main`" row is two runs of the same binary (187 + 413 starts, 3 + 4 crashes); the second run was a top-up after the first stopped on the 10 GiB free-disk check.
- **What it shows:** 0/600 after against 7/600 before. Fisher's exact test: two-sided p = 0.0154 (one-sided 0.0077). The Wilson intervals overlap slightly (before lower bound 0.57%, after upper bound 0.64%). It shows the crash rate dropped in these runs; it does not show the rate is zero, and it does not by itself prove the cause.
- **Independent rerun:** a separate verification ran 300 starts per arm and saw 0 crashes in both, so the base did not reproduce there. Pooled: 7/900 before vs 0/900 after, Fisher two-sided p = 0.0154.
- **Workload not balanced:** each start's warmup page comes from `start % 120` over the pair list. The arms do not cover the pages equally (after: 5 starts per page; before: 4 to 6, because it is 187 + 413 starts, each run restarting at 0). The comparison is not adjusted for that.

## Backtrace

All 10 crash reports (3 from the P0.6 build, 7 from the "before" build) have the same crashing thread, and in all 10 the main thread is creating the first job's GL context. The crashing thread (symbols from the macOS crash report; libservo frames are not stripped):

```text
Thread SystemFontService  KERN_INVALID_ADDRESS at 0x0 (0x8 in some reports)
  CoreFoundation         -[__NSDictionaryM objectForKey:]
  CoreFoundation         _CFBundleGetInfoDictionaryBoolean
  CoreFoundation         __CFBundleFollowParentLocalization_block_invoke
  libdispatch.dylib      _dispatch_once_callout
  CoreFoundation         CFBundleCopyBundleLocalizations
  CoreFoundation         _CFBundleCopyLanguageSearchListInBundle
  CoreFoundation         CFBundleCopyResourceURL
  CoreFoundation         _CFBundleGetStringsSources
  CoreFoundation         CFBundleGetLocalInfoDictionary
  CoreFoundation         CFBundleGetValueForInfoDictionaryKey
  libFontRegistry.dylib  TLocalFontRegistry::RegisterBundleFonts(TLocalFontRegistryImp&)
  libsystem_pthread      pthread_once
  libFontRegistry.dylib  TLocalFontRegistry::TLocalFontRegistry()
  libFontRegistry.dylib  XTCopyAvailableFamilyNames2
  CoreText               CTFontManagerCopyAvailableFontFamilyNames
  servo-render           fonts::platform::macos::font_list::for_each_available_family
  (Servo SystemFontService thread start)
```

At the same moment, in every report, the main thread is creating the first job's rendering context. How deep it is varies: in 8 of 10 its top frames are `_os_once.cold.1` / `_os_once` / `pthread_once` under `CGLChoosePixelFormat` (inside OpenGL's one-time init, top frames not in CoreFoundation); in 1 (report 133610) the top frame is unsymbolicated, with no image name, directly under `create_context_descriptor`, so it is not known whether it is in OpenGL; only in 1 is it inside CoreFoundation's bundle code, shown here:

```text
Thread 0 (main), report 133600 (the only one with CoreFoundation frames on main)
  CoreFoundation         _CFBundleLogSourceLocation
  CoreFoundation         CFBundleGetLocalInfoDictionary
  CoreFoundation         CFBundleGetValueForInfoDictionaryKey
  CarbonCore             initializeOurBundleInformation() block
  libdispatch.dylib      _dispatch_once_callout
  CarbonCore             _CSCheckFix
  OpenGL                 (pthread_once handler)
  libsystem_pthread      pthread_once
  OpenGL                 CGLChoosePixelFormat
  servo-render           surfman::cgl::device::Device::create_context_descriptor
  servo-render           paint_api::rendering_context::SurfmanRenderingContext::new
  servo-render           paint_api::rendering_context::SoftwareRenderingContext::new
  servo-render           servo_render::Engine::render
  servo-render           servo_render::main
```

## Likely mechanism (hypothesis)

1. `ServoBuilder::build` starts Servo's `SystemFontService` thread. Its first act is to list the system font families (`refresh_local_families` → `for_each_available_family` → `CTFontManagerCopyAvailableFontFamilyNames`). On first use, CoreText's font registry looks up main-bundle info-dictionary values (`CFBundleGetValueForInfoDictionaryKey`) to register bundle fonts. (Seen in the crashing stack.)
2. `servo-render` emits `ready` right after `build()` returns. The harness sends the first job at once, and `Engine::render` creates the first `SoftwareRenderingContext`. Through surfman (`create_context_descriptor`) this calls `CGLChoosePixelFormat`, which runs OpenGL's one-time init. (`create_context_descriptor` is in all 10 main-thread stacks; `CGLChoosePixelFormat` appears explicitly in 9; the 10th has an unsymbolicated top frame with no image name.) In one report that init is itself in CarbonCore → `CFBundleGetValueForInfoDictionaryKey` → `CFBundleGetLocalInfoDictionary`.
3. **Hypothesis, not shown:** the two paths race on shared CoreFoundation bundle state, and the font thread reads a dictionary that is not fully built. The reports do not show that both threads touch the same dictionary object, which thread writes, or the order; in 9 of 10 reports main is not in CoreFoundation at the moment of the crash.

This hypothesis fits what was observed:

- **Only the first job crashes.** Later jobs reuse the done init. Every crash in P0.6 and here has `jobs_ok = 0`.
- **The `--teardown` mode does not matter.** Teardown runs after a job; the race is before the first job ends. The P0.6 spread across modes (5/200 vs 0 to 2/200) is within the noise of a rate this small.
- **Retry works most of the time** (P0.7): a fresh process is a new roll of the same race.

## Mitigation

`Engine::new` calls `warm_up_gl()` before `ServoBuilder::build`. It creates and drops a 1x1 `SoftwareRenderingContext`, so, **when it succeeds**, OpenGL's one-time (`pthread_once`) init has run on the main thread before the font thread exists. Only that one-time init moves earlier: the first job still creates its own context after `ServoBuilder::build` has started the font thread, and nothing waits for font enumeration to finish, so that context creation can still overlap it. Whether that also completes the CoreFoundation state the font thread needs is part of the hypothesis above. If the warm-up fails, it is only logged (`servo-render: GL warm-up failed: …`) and start-up continues as before, without the mitigation. Cost: `init_ms` (time to `ready`) goes from about 2 ms to about 38 ms on a warm machine (5 runs each), but the first job no longer pays the same GL init, so the time to the first result barely changes. A warm-up failure is logged and not fatal. What the jobs do after a failed warm-up is not verified (a job's own context creation may or may not fail the same way).

Not chosen:

- **Wait for font init before `ready`.** Servo registers its `system-fonts` memory reporter only after `refresh_local_families` returns, so polling the memory report would tell when the font thread is done. That also covers other CoreFoundation users on the main thread, but it adds a poll loop and depends on a Servo internal (the reporter name). Kept in reserve if a crash with a different main-thread stack shows up.
- **Patch libservo or report upstream.** Out of scope for this probe. The crashing frames are in CoreFoundation, and the hypothesis is a thread-safety problem there that libservo exposes by doing CoreText work on a thread while the embedder does GL work on the main thread; that is not proven.

## What is not established

- **A standalone reproducer.** A minimal C program that runs `CTFontManagerCopyAvailableFontFamilyNames` on one thread and `CGLChoosePixelFormat` on the main thread did not crash in 1000 runs, nor in 1400 runs with delays from 0 to 8 ms between the two. The window seems to need more of Servo's start-up state (other threads, timing). The hypothesis rests on the crash reports and on the before/after rate, not on a reproducer.
- **That it is the same dictionary, and who writes it.** The stacks show overlapping init paths only.
- **That the rate is zero after the mitigation.** 0/600 (and 0/300 in the independent rerun) bounds it below 0.64% (Wilson 95%, n = 600); the before arm also had 0/300 in that rerun.
- **Other CoreFoundation racers.** Servo's network stack reads the preferred languages (`CFLocaleCopyPreferredLanguages`) on first use. No crash report points at it.
- **Other macOS versions.** Measured on one machine and OS version only.

## Test

`cargo test --release --manifest-path poc/servo-render/Cargo.toml` runs two unit tests for `warm_up_gl` (it creates a context before Servo exists, and it can run again). They need a Mac with OpenGL and are not in CI (CI runs the Python harness tests only). The race itself cannot be forced in a unit test; the crash-rate table above is the check.
