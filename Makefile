.PHONY: p0 p0-quick p0_5 p0_5-quick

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
