#!/usr/bin/env python3
"""Formal invariant verification for omarchy-qbittorrent using Z3."""
import sys
from z3 import Bool, Int, Real, RealVal, Solver, And, Or, Not, If, sat, unsat


def main():
    # Inv-1: Consistency between bridge summarize() `incomplete` count and Torrent.js inFilter("downloading"/"seeding")
    # Confirm legacy bug: bridge counted `progress < 1` without checking `kind != "done"`, disagreeing with Torrent.js!
    s = Solver()
    prog = Real("prog")
    is_done = Bool("is_done")
    s.add(prog >= 0, prog <= 1)
    legacy_incomplete = prog < 1
    ui_downloading = And(prog < 1, Not(is_done))
    s.add(legacy_incomplete != ui_downloading)
    assert s.check() == sat
    m = s.model()
    print(f"[COUNTEREXAMPLE CONFIRMED ON LEGACY] Inv-1 (incomplete vs inFilter): prog={m[prog]}, is_done={m[is_done]}")

    # Fixed bridge uses `prog < 1 and not is_done`: prove downloading + seeding == total and disjoint!
    s = Solver()
    prog = Real("prog")
    is_done = Bool("is_done")
    s.add(prog >= 0, prog <= 1)
    bridge_inc = And(prog < 1, Not(is_done))
    ui_dl = And(prog < 1, Not(is_done))
    ui_seed = Or(prog >= 1, is_done)
    s.add(Or(bridge_inc != ui_dl, ui_dl == ui_seed))
    assert s.check() == unsat
    print("[PROVED UNSAT] Inv-1 (fixed): bridge incomplete == inFilter('downloading') == !inFilter('seeding') universally")

    # Inv-2: shouldSyncPort cooldown under NTP clock rollback
    # Confirm legacy bug: `now - lastAt < 120000` blocks indefinitely if clock steps backward (now < lastAt)!
    s = Solver()
    now, last_at = Int("now"), Int("last_at")
    legacy_blocked = (now - last_at) < 120000
    s.add(now < last_at, Not(legacy_blocked))
    assert s.check() == unsat  # legacy ALWAYS blocked on rollback!
    print("[COUNTEREXAMPLE CONFIRMED ON LEGACY] Inv-2 (shouldSyncPort rollback): any now < lastAt locked out port sync")

    # Fixed rule: blocked <=> 0 <= now - lastAt < 120000
    s = Solver()
    now, last_at = Int("now"), Int("last_at")
    dt = now - last_at
    fixed_blocked = And(dt >= 0, dt < 120000)
    # Prove: (now < last_at => not blocked) AND (now >= last_at + 120000 => not blocked)
    s.add(Or(And(now < last_at, fixed_blocked), And(now >= last_at + 120000, fixed_blocked)))
    assert s.check() == unsat
    print("[PROVED UNSAT] Inv-2 (fixed): shouldSyncPort cooldown only holds within [0, 120000) ms, never locks on rollback")

    # Inv-3: percent(progress) never displays 100% when progress < 1
    s = Solver()
    p = Real("p")
    s.add(p >= 0, p < 1)
    # floor(p * 100) <= 99 for all 0 <= p < 1
    pct = Int("pct")
    s.add(pct <= p * 100, pct + 1 > p * 100, pct >= 100)
    assert s.check() == unsat
    print("[PROVED UNSAT] Inv-3: percent(p) is strictly < 100% whenever p < 1")

    # Inv-4: pollInterval() bounds [1500, 30000] and closed-app 30s power-saving rule (commit ea11942)
    s = Solver()
    watching, reachable, expecting, not_running, downloading = Bool("w"), Bool("r"), Bool("e"), Bool("nr"), Bool("d")
    interval = If(watching, 1500,
               If(Not(reachable), If(expecting, 2000, If(not_running, 30000, 15000)),
               If(downloading, 3000, 10000)))
    # Prove bounds AND that closed non-watched non-expecting app always polls at 30000 ms
    closed_idle = And(Not(watching), Not(reachable), Not(expecting), not_running)
    s.add(Or(interval < 1500, interval > 30000, And(closed_idle, interval != 30000)))
    assert s.check() == unsat
    print("[PROVED UNSAT] Inv-4: pollInterval() in [1500, 30000] and closed idle app always polls at 30s")

    return 0


if __name__ == "__main__":
    sys.exit(main())
