# servo-render start-up SIGSEGV: root cause and fix

P0.6 found that `servo-render` sometimes dies with SIGSEGV on the first job of a process, in Servo's font service ([p0_6-teardown.md](p0_6-teardown.md), "Crash check"). P0.7 added a retry and left the cause open ([p0_7-crash-retry.md](p0_7-crash-retry.md)). This note names the cause and adds a fix in `servo-render`.

**Result in one line:** two threads initialise the same CoreFoundation state at the same time. The main thread creates the first OpenGL context for the first job; Servo's `SystemFontService` thread, spawned by `ServoBuilder::build` just before, makes its first CoreText call. Both look up the main bundle's info dictionary, and the font thread crashes on a null dictionary entry. The crash is in Apple's frameworks (CoreFoundation), not in our code and not in libservo's own code. Our code sets up the timing: `servo-render` says `ready` right after `build()`, and the harness sends the first job at once. The fix creates one throwaway 1x1 GL context **before** `ServoBuilder::build`, so OpenGL's one-time init is done before the font thread exists. With `signal` teardown, 600 starts each: 7 SIGSEGV before, 0 after.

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
- **What it shows:** 0 crashes in 600 starts after, against 7 in 600 before. Fisher's exact test gives p ≈ 0.008 one-sided (≈ 0.016 two-sided). The Wilson intervals still overlap slightly (0.57% vs 0.64%), so this run alone does not prove the rate is zero; it shows the rate dropped, and the crash reports (below) show why the fix targets the right overlap.

## Backtrace

All crash reports (3 from the P0.6 build, 7 from the "before" build) have the same two threads. The crashing thread (symbols from the macOS crash report; libservo frames are not stripped):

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

At the same moment, in every report, the main thread is inside OpenGL's one-time init for the first job's rendering context:

```text
Thread 0 (main)
  CoreFoundation         _CFBundleLogSourceLocation          (in one report; others are a frame or two later)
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

## Why it happens

1. `ServoBuilder::build` starts Servo's `SystemFontService` thread. Its first act is to list the system font families (`refresh_local_families` → `for_each_available_family` → `CTFontManagerCopyAvailableFontFamilyNames`). On first use, CoreText's font registry reads the main bundle's info dictionary to register bundle fonts.
2. `servo-render` emits `ready` right after `build()` returns. The harness sends the first job at once, and `Engine::render` creates the first `SoftwareRenderingContext`. Through surfman this calls `CGLChoosePixelFormat`, whose one-time init (CarbonCore) reads the same main-bundle info dictionary.
3. Both threads are inside CoreFoundation's lazy init of that dictionary at once. The font thread finds a dictionary that is not fully built and dereferences a null entry.

This fits everything seen so far:

- **Only the first job crashes.** Later jobs reuse the done init. Every crash in P0.6 and here has `jobs_ok = 0`.
- **The `--teardown` mode does not matter.** Teardown runs after a job; the race is before the first job ends. The P0.6 spread across modes (5/200 vs 0 to 2/200) is within the noise of a rate this small.
- **Retry works most of the time** (P0.7): a fresh process is a new roll of the same race.

## Fix

`Engine::new` calls `warm_up_gl()` before `ServoBuilder::build`. It creates and drops a 1x1 `SoftwareRenderingContext`, so OpenGL's `pthread_once` init (and with it the CoreFoundation bundle init) is done on the main thread before the font thread exists. The font thread then finds the dictionary already built. Cost: `init_ms` (time to `ready`) goes from about 2 ms to about 38 ms on a warm machine (5 runs each), but the first job no longer pays the same GL init, so the time to the first result barely changes. A warm-up failure is logged and not fatal; each job would then fail on its own context with the same error.

Not chosen:

- **Wait for font init before `ready`.** Servo registers its `system-fonts` memory reporter only after `refresh_local_families` returns, so polling the memory report would tell when the font thread is done. That also covers other CoreFoundation users on the main thread, but it adds a poll loop and depends on a Servo internal (the reporter name). Kept in reserve if a crash with a different main-thread stack shows up.
- **Patch libservo or report upstream.** Out of scope for this probe. The bug is a CoreFoundation thread-safety problem; libservo only exposes it by doing CoreText work on a thread while the embedder does GL work on the main thread.

## What is not established

- **A standalone reproducer.** A minimal C program that runs `CTFontManagerCopyAvailableFontFamilyNames` on one thread and `CGLChoosePixelFormat` on the main thread did not crash in 1000 runs, nor in 1400 runs with delays from 0 to 8 ms between the two. The window seems to need more of Servo's start-up state (other threads, timing). The claim rests on the crash reports and on the before/after rate, not on a reproducer.
- **Other CoreFoundation racers.** Servo's network stack reads the preferred languages (`CFLocaleCopyPreferredLanguages`) on first use. No crash report points at it.
- **Other macOS versions.** Measured on one machine and OS version only.

## Test

`cargo test --release --manifest-path poc/servo-render/Cargo.toml` runs two unit tests for `warm_up_gl` (it creates a context before Servo exists, and it can run again). They need a Mac with OpenGL and are not in CI (CI runs the Python harness tests only). The race itself cannot be forced in a unit test; the crash-rate table above is the check.
