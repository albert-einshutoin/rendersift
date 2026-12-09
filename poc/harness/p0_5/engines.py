"""One render contract for both engines.

job = {id, url, width, height, out_settled, timeout_ms, settle_ms, stabilize_js, probe_js}
Sequence (identical on both): navigate -> load event -> poll window.__p0Ready -> evaluate
stabilize_js -> wait settle_ms -> viewport screenshot -> evaluate probe_js (the detector).
Servo runs it inside poc/servo-render (WebView::evaluate_javascript); Chromium via Playwright
(page.evaluate). Result keys follow servo-render's JobResult.
"""
from __future__ import annotations

import asyncio
import time

from playwright.async_api import Browser, Error as PWError, TimeoutError as PWTimeout

from p0.chromium import READY_POLL_S


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def servo_job(job: dict) -> dict:
    """servo-render job: no native capture (out_native omitted), stabilizer + detector attached."""
    return {**job, "out_native": None}


async def chromium_render(browser: Browser, job: dict) -> dict:
    res = {"id": job["id"], "status": "ok", "error": None, "t_load_ms": None, "t_marker_ms": None,
           "t_settled_ms": None, "t_probe_ms": None, "probe_result": None, "stabilize_error": None,
           "marker_seen": False, "load_complete": False, "page_errors": [], "console_errors": []}
    timeout = job["timeout_ms"]
    t0 = time.perf_counter()
    ctx = await browser.new_context(viewport={"width": job["width"], "height": job["height"]}, device_scale_factor=1)
    page = await ctx.new_page()
    page.on("pageerror", lambda e: res["page_errors"].append(str(e)))
    page.on("console", lambda m: m.type == "error" and res["console_errors"].append(m.text))
    try:
        await page.goto(job["url"], wait_until="load", timeout=timeout)
        res["load_complete"] = True
        res["t_load_ms"] = _ms(t0)
        deadline = t0 + timeout / 1000
        while time.perf_counter() < deadline:
            if await page.evaluate("window.__p0Ready === true"):
                res["marker_seen"] = True
                break
            await asyncio.sleep(READY_POLL_S)
        res["t_marker_ms"] = _ms(t0)
        if job.get("stabilize_js"):
            try:
                await page.evaluate(job["stabilize_js"])
            except PWError as e:
                res["stabilize_error"] = str(e).splitlines()[0]
        await asyncio.sleep(job["settle_ms"] / 1000)
        # caret="hide" is Playwright's default; the stabilizer also hides it on both engines.
        await page.screenshot(path=job["out_settled"], timeout=timeout)
        res["t_settled_ms"] = _ms(t0)
        if job.get("probe_js"):
            out = await page.evaluate(job["probe_js"])
            if not isinstance(out, str):
                raise PWError(f"probe returned {type(out).__name__}, expected string")
            res["probe_result"] = out
            res["t_probe_ms"] = _ms(t0)
    except PWTimeout as e:
        res.update(status="timeout", error=str(e).splitlines()[0])
    except PWError as e:
        res.update(status="error", error=str(e).splitlines()[0])
    finally:
        try:
            await ctx.close()
        except PWError:
            pass
    res["t_total_ms"] = _ms(t0)
    return res
