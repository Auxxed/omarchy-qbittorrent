#!/usr/bin/env python3
"""Reproducible benchmark: main vs optimized bridge/qbt.py summarize() on 15,000 torrents."""
import importlib.util
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent


def load_mod(name, src):
    spec = importlib.util.spec_from_loader(name, loader=None)
    mod = importlib.util.module_from_spec(spec)
    exec(compile(src, f"<{name}>", "exec"), mod.__dict__)
    return mod


def main():
    old_m = load_mod("qbt_old", subprocess.check_output(["git", "show", "d8bf4808042c:bridge/qbt.py"], cwd=ROOT, text=True))
    new_m = load_mod("qbt_new", (ROOT / "bridge" / "qbt.py").read_text())

    states = ["stalledUP", "uploading", "pausedUP", "downloading", "stalledDL", "error"]
    now = 1_750_000_000
    raw = [{
        "hash": f"{i:040x}",
        "name": f"Linux ISO Distribution Release #{i} (x86_64) [2026]",
        "state": states[i % len(states)],
        "progress": 1.0 if i % 6 < 3 else (i % 100) / 100.0,
        "dlspeed": (i % 50) * 1024 if i % 6 == 3 else 0,
        "upspeed": (i % 30) * 512 if i % 6 == 1 else 0,
        "eta": 3600, "size": 4_000_000_000, "amount_left": 100_000,
        "ratio": 1.5, "num_seeds": 10, "num_leechs": 2,
        "added_on": now - i * 10, "completion_on": now - 5000 - i,
    } for i in range(15000)]

    # Warmup
    c1, t1, d1 = old_m.summarize(raw[:500], now)
    c2, t2, d2 = new_m.summarize(raw[:500], now)
    assert (c1, t1, d1) == (c2, t2, d2)

    t0 = time.perf_counter()
    c_old, top_old, done_old = old_m.summarize(raw, now)
    dt_old = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    c_new, top_new, done_new = new_m.summarize(raw, now)
    dt_new = (time.perf_counter() - t1) * 1000

    assert (c_old, top_old, done_old) == (c_new, top_new, done_new)
    print(f"summarize(15,000 torrents): baseline={dt_old:.2f} ms, optimized={dt_new:.2f} ms -> {dt_old / dt_new:.1f}x faster")


if __name__ == "__main__":
    main()
