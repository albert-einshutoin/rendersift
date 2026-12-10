.PHONY: p0 p0-quick p0_5 p0_5-quick p0_6 p0_6-quick p0_6-control p0_6-default test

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
	./poc/run_p0_6.sh --quick

# Extra 8-parallel reps of the 200 ms baseline vs none (run after p0_6; then re-run the analysis).
p0_6-control:
	./poc/run_p0_6.sh --phases tput --modes fixed200,none --parallel 8 --tput-reps 6 --out ../results/p0_6/control_x8

# The defaults chosen after P0.6 (--teardown=signal, restart servo-render every 100 jobs) vs the 200 ms baseline.
p0_6-default:
	./poc/run_p0_6.sh --phases seq --modes fixed200,default --out ../results/p0_6/default_recycle

# Harness tests (crash retry with a stub engine, work-dir guard); no Servo build needed. See docs/p0_7-crash-retry.md.
test:
	cd poc/harness && uv run python -m unittest discover -s tests -v
