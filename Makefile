.PHONY: p0 p0-quick p0_5 p0_5-quick p0_6 p0_6-quick

# Full P0 feasibility benchmark (Servo vs Chromium). See docs/p0-feasibility.md.
p0:
	./poc/run.sh

p0-quick:
	./poc/run.sh --quick --out /tmp/p0-quick

# P0.5 layout-bug detection parity (Servo pre-check vs Chromium ground truth). See docs/p0_5-bug-detection.md.
p0_5:
	./poc/run_p0_5.sh

p0_5-quick:
	./poc/run_p0_5.sh --quick --out /tmp/p0_5-quick

# P0.6 servo-render teardown study (fixed 200 ms vs none / signal / deferred / reuse). See docs/p0_6-teardown.md.
p0_6:
	./poc/run_p0_6.sh

p0_6-quick:
	./poc/run_p0_6.sh --quick --out /tmp/p0_6-quick
