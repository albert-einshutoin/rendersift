"""Entry point: python -m p0.run [--quick] [--phases cold,warm,throughput]"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import platform
import subprocess
import time

import psutil

from . import analyze, chromium, portable, run_work_dir
from .bench import Bench
from .server import FIXTURES, Servers
from .servo import SERVO_BIN

REPO = FIXTURES.parents[1]


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as e:
        return f"unavailable ({e})"


def environment(chromium_version: str) -> dict:
    lock = (REPO / "poc/servo-render/Cargo.lock").read_text()
    servo_ver = lock.split('name = "servo"\nversion = "', 1)[1].split('"', 1)[0]
    return {
        "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "cpu": sh("sysctl", "-n", "machdep.cpu.brand_string"), "cores": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total, "os": f"{sh('sw_vers', '-productName')} {sh('sw_vers', '-productVersion')} ({sh('sw_vers', '-buildVersion')})",
        "kernel": platform.platform(), "python": platform.python_version(), "rustc": sh("rustc", "--version"),
        "node": sh("node", "--version"), "servo_crate": servo_ver, "servo_bin": portable(SERVO_BIN),
        "playwright": sh("uv", "pip", "show", "playwright").split("Version: ")[-1].split("\n")[0],
        "chromium": chromium_version, "chromium_launch": chromium.LAUNCH,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="cold,warm,throughput")
    ap.add_argument("--cold-runs", type=int, default=3)
    ap.add_argument("--warm-runs", type=int, default=10)
    ap.add_argument("--parallel", default="1,4,8")
    ap.add_argument("--engines", default="servo,chromium")
    ap.add_argument("--pages", default="", help="comma-separated page ids (default: all)")
    ap.add_argument("--quick", action="store_true", help="2 pages, 1 cold run, 2 warm runs, parallel 1,4")
    ap.add_argument("--out", default=str(REPO / "poc/results"))
    args = ap.parse_args()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    work = run_work_dir(stamp)  # refuses a work dir inside the repo before anything is created
    manifest = json.loads((FIXTURES / "pages.json").read_text())
    pages = manifest["pages"]
    if args.quick:
        args.pages, args.cold_runs, args.warm_runs, args.parallel = "s01-typography,r04-fetch", 1, 2, "1,4"
    if args.pages:
        wanted = set(args.pages.split(","))
        pages = [p for p in pages if p["id"] in wanted]
    phases = set(args.phases.split(","))
    engines = set(args.engines.split(","))
    parallel = [int(n) for n in args.parallel.split(",")]

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("runs.csv", "throughput.csv"):
        (out / stale).unlink(missing_ok=True)
    started = time.perf_counter()

    driver_ms: list[float] = []

    async def chromium_phases(bench: Bench) -> str:
        if "cold" in phases:
            print("[chromium] playwright driver start", flush=True)
            driver_ms.extend(await chromium.driver_start_ms(args.cold_runs * 3))
        async with chromium.ChromiumSession() as session:
            version = await session.version()
            if "cold" in phases:
                print("[chromium] cold", flush=True)
                await bench.chromium_cold(session, args.cold_runs)
            if "warm" in phases:
                print("[chromium] warm", flush=True)
                await bench.chromium_warm(session, args.warm_runs)
            if "throughput" in phases:
                for n in parallel:
                    print(f"[chromium] throughput x{n}", flush=True)
                    await bench.chromium_throughput(session, n)
            return version

    with Servers() as servers:
        bench = Bench(servers, pages, manifest["viewports"], work, out)
        print(f"{len(bench.cases)} cases; PNGs under {work}", flush=True)
        if "servo" in engines:
            if "cold" in phases:
                print("[servo] cold", flush=True)
                bench.servo_cold(args.cold_runs)
            if "warm" in phases:
                print("[servo] warm", flush=True)
                bench.servo_warm(args.warm_runs)
            if "throughput" in phases:
                for n in parallel:
                    print(f"[servo] throughput x{n}", flush=True)
                    bench.servo_throughput(n)
        chromium_version = asyncio.run(chromium_phases(bench)) if "chromium" in engines else "not run"

    env = environment(chromium_version)
    env.update(run_id=stamp, work_dir=portable(work), bench_wall_s=round(time.perf_counter() - started, 1),
               cold_runs=args.cold_runs, warm_runs=args.warm_runs, parallel=parallel, pages=len(pages),
               playwright_driver_start_ms=[round(x, 1) for x in driver_ms])
    (out / "environment.json").write_text(json.dumps(env, indent=1))
    print("[analyze]", flush=True)
    # Only the canonical run publishes images into docs/; ad-hoc runs keep theirs next to the CSV.
    canonical = out.resolve() == (REPO / "poc/results").resolve()
    analyze.main(out, work, REPO / "docs/p0-assets" if canonical else out / "assets",
                 REPO / "docs/p0-feasibility.md" if canonical else None)
    print(f"done in {time.perf_counter() - started:.0f}s -> {out}", flush=True)


if __name__ == "__main__":
    main()
