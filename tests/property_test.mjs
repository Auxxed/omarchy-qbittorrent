import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const src = fs.readFileSync(path.join(ROOT, "Torrent.js"), "utf8").replace(/^\.pragma library\s*/, "");
const T = new Function(src + "\nreturn {plain,bytes,rate,compactRate,percent,inFilter,filterRows,filterTotal,barState,tooltip,shouldSyncPort,newlyDone,pollInterval,noticeText,MAX_KNOWN}")();

function makeRng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Bug-fix property (commit ea11942): closed qBittorrent is not an alert & polls every 30s
test("Bug-fix property (ea11942): not-running is never an alert, polls at 30s idle / 2s expecting", () => {
  for (const showSpeed of [true, false]) {
    const bs = T.barState({ reachable: false, running: false, problem: "not-running" }, showSpeed);
    assert.equal(bs.alert, false);
    assert.equal(bs.dimmed, true);
  }
  assert.equal(T.pollInterval({ watching: false, reachable: false, expecting: false, problem: "not-running" }), 30000);
  assert.equal(T.pollInterval({ watching: false, reachable: false, expecting: true, problem: "not-running" }), 2000);
  assert.match(T.tooltip({ reachable: false, problem: "not-running" }, 0), /Right click starts it/);
});

// Regression property (Z3 counterexample): shouldSyncPort never locks out on clock rollback
test("Property (Z3 regression): shouldSyncPort allows sync on clock rollback and after 120s cooldown", () => {
  const rng = makeRng(0x51c0001);
  for (let i = 0; i < 300; i++) {
    const lastAt = 1_000_000 + Math.floor(rng() * 500_000);
    const delta = Math.floor(rng() * 300_000) - 100_000;
    const ok = T.shouldSyncPort({ follow: true, reachable: true, busy: false, vpnPort: 51413, listenPort: 6881, lastPort: 51413, lastAt, now: lastAt + delta });
    assert.equal(ok, !(delta >= 0 && delta < 120000));
  }
});

test("Property: inFilter partitions torrents cleanly between downloading and seeding", () => {
  const rng = makeRng(0xabc123);
  const kinds = ["error", "downloading", "stalled", "queued", "checking", "seeding", "stopped", "done", "other"];
  for (let i = 0; i < 400; i++) {
    const t = { kind: kinds[Math.floor(rng() * kinds.length)], progress: rng() < 0.2 ? 1 : rng(), dl: 0, up: 0 };
    const dl = T.inFilter(t, "downloading"), sd = T.inFilter(t, "seeding");
    assert.equal(dl !== sd, true, `Not partitioned for kind=${t.kind} progress=${t.progress}`);
  }
});

test("Property: newlyDone is bounded by MAX_KNOWN, never duplicates, and stays silent when unprimed", () => {
  const rng = makeRng(0xfeed1234);
  let known = [];
  for (let step = 0; step < 50; step++) {
    const done = Array.from({ length: 15 }, () => {
      const h = (Math.floor(rng() * 600)).toString(16).padStart(40, "0");
      return { hash: h, name: "t-" + h.slice(0, 6), completed: 1700000000 + step };
    });
    const primed = step > 0;
    const res = T.newlyDone(known, done, primed);
    assert.ok(res.known.length <= T.MAX_KNOWN);
    assert.equal(new Set(res.known).size, res.known.length);
    if (!primed) assert.equal(res.fresh.length, 0);
    known = res.known;
  }
});
