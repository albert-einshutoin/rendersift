"""Peak RSS of a process tree, sampled on a background thread."""
from __future__ import annotations

import threading
import time
from typing import Callable

import psutil

SAMPLE_INTERVAL_S = 0.02


def tree_rss(root: psutil.Process, include: Callable[[psutil.Process], bool] = lambda p: True) -> int:
    """Sum of RSS over `root` and its descendants that pass `include`."""
    total = 0
    try:
        procs = [root, *root.children(recursive=True)]
    except psutil.Error:
        return 0
    for proc in procs:
        try:
            if include(proc):
                total += proc.memory_info().rss
        except psutil.Error:  # process exited between listing and sampling
            continue
    return total


class PeakSampler:
    """`with PeakSampler(roots) as s: ...` then read `s.peak` (bytes)."""

    def __init__(self, roots: Callable[[], list[psutil.Process]], include=lambda p: True):
        self._roots = roots
        self._include = include
        self.peak = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _sample(self):
        seen, total = set(), 0
        for root in self._roots():
            try:
                procs = [root, *root.children(recursive=True)]
            except psutil.Error:
                continue
            for proc in procs:
                if proc.pid in seen:
                    continue
                seen.add(proc.pid)
                try:
                    if self._include(proc):
                        total += proc.memory_info().rss
                except (psutil.Error, SystemError, OSError):  # exited or access denied mid-sample
                    continue
        self.peak = max(self.peak, total)

    def _run(self):
        while not self._stop.is_set():
            self._sample()
            time.sleep(SAMPLE_INTERVAL_S)

    def __enter__(self):
        self._sample()
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self._sample()
