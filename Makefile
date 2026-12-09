.PHONY: p0 p0-quick

# Full P0 feasibility benchmark (Servo vs Chromium). See docs/p0-feasibility.md.
p0:
	./poc/run.sh

p0-quick:
	./poc/run.sh --quick --out /tmp/p0-quick
