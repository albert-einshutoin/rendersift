"""Playwright + Chromium runner (async API so one browser can serve N pages).

Uses `channel="chromium"` (full Chromium in new-headless mode). The default
`chromium-headless-shell` hangs in page.screenshot ("waiting for fonts") on
this macOS build; see docs/p0-feasibility.md.
"""
from __future__ import annotations

import asyncio
import os
import time

import psutil

from . import CACHE
from playwright.async_api import Browser, Error as PWError, TimeoutError as PWTimeout, async_playwright

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(CACHE / "pw-browsers"))
READY_POLL_S = 0.05
LAUNCH = {"channel": "chromium", "headless": True}


def is_chromium(proc: psutil.Process) -> bool:
    """Chromium browser/renderer/GPU/utility processes (excludes the Node driver)."""
    try:
        name = proc.name().lower()
    except (psutil.Error, SystemError, OSError):  # macOS may deny KERN_PROCARGS2 for short-lived helpers
        return False
    return "chromium" in name or "chrome" in name


def ms_since(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


async def render(browser: Browser, job: dict) -> dict:
    """Same contract as servo-render's JobResult."""
    result = {"id": job["id"], "status": "ok", "error": None, "t_native_ms": None, "t_settled_ms": None,
              "marker_at_native": None, "marker_seen": False, "load_complete": False,
              "console_errors": [], "page_errors": []}
    timeout = job["timeout_ms"]
    t0 = time.perf_counter()
    ctx = await browser.new_context(viewport={"width": job["width"], "height": job["height"]}, device_scale_factor=1)
    page = await ctx.new_page()
    crashed: list[str] = []
    page.on("pageerror", lambda e: result["page_errors"].append(str(e)))
    page.on("console", lambda m: m.type == "error" and result["console_errors"].append(m.text))
    page.on("crash", lambda _p: crashed.append("renderer crashed"))
    try:
        await page.goto(job["url"], wait_until="load", timeout=timeout)
        result["load_complete"] = True
        await page.screenshot(path=job["out_native"], timeout=timeout)
        result["t_png_abs"] = time.perf_counter()  # cold time stops here, not after the probes below
        result["t_native_ms"] = ms_since(t0)
        result["marker_at_native"] = await page.evaluate("window.__p0Ready === true")
        if job.get("out_settled"):
            deadline = t0 + timeout / 1000
            while time.perf_counter() < deadline:
                if await page.evaluate("window.__p0Ready === true"):
                    result["marker_seen"] = True
                    break
                await asyncio.sleep(READY_POLL_S)
            await asyncio.sleep(job["settle_ms"] / 1000)
            await page.screenshot(path=job["out_settled"], timeout=timeout)
            result["t_settled_ms"] = ms_since(t0)
        probe = await page.evaluate("window.__p0Errors || []")
        # pageerror events and the probe's window.onerror overlap; keep unique messages.
        result["page_errors"] = list(dict.fromkeys([*result["page_errors"], *map(str, probe)]))
    except PWTimeout as e:
        result.update(status="timeout", error=str(e).splitlines()[0])
    except PWError as e:
        status = "crash" if crashed or "crash" in str(e).lower() else "error"
        result.update(status=status, error=str(e).splitlines()[0])
    finally:
        try:
            await ctx.close()
        except PWError:
            pass
    return result


async def driver_start_ms(runs: int) -> list[float]:
    """Time to start the Playwright driver (Node) alone; the cold metric starts after it."""
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        pw = await async_playwright().start()
        times.append((time.perf_counter() - t0) * 1000)
        await pw.stop()
    return times


class ChromiumSession:
    """`async with ChromiumSession() as s:` — one Playwright driver, browsers on demand."""

    async def __aenter__(self):
        self._pw = await async_playwright().start()
        return self

    async def launch(self) -> Browser:
        return await self._pw.chromium.launch(**LAUNCH)

    async def version(self) -> str:
        browser = await self.launch()
        try:
            return browser.version
        finally:
            await browser.close()

    async def __aexit__(self, *exc):
        await self._pw.stop()
