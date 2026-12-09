"""RenderSift P0 harness: Servo (embedded via libservo) vs Playwright + Chromium."""
import os
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[3]
# Heavy, machine-local state (cargo target, Playwright browsers, run PNGs). Never committed.
CACHE = pathlib.Path(os.environ.get("P0_CACHE", REPO / ".p0-cache"))
