# RenderSift

A lightweight visual verification runtime for AI coding agents. Render, compare, and verify web interfaces without requiring Chromium.

## Status

Proof of concept. On 40 self-written layout-bug cases, Servo and Chromium both reach recall **A 40/40** (lenient, the headline), with B 36/40 (element or ancestor) and C 28/40 (strict `#target`) shown beside it. False positives are 0/20 on the clean pairs and 0/16 on the near-miss set, on both engines. See [docs/p0_5-bug-detection.md](docs/p0_5-bug-detection.md).
