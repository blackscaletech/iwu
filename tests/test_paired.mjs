import assert from "node:assert/strict";
import test from "node:test";

import { pairedBounds } from "../iwu.mjs";

test("one pass over a matched job stream can expose a reversal", () => {
  const rows = [[0, 1, 0, 0], [0, 1, 0, 0], [1, 1, 0, 1], [1, 1, 0, 1], [0, 0, 1, 1]];
  assert.deepEqual(pairedBounds(rows.values(), 2), { n: 5, m: 2, lo: -1, hi: 3, tight: 1, relaxed: 1 });
});

test("nesting fixes some unknown flags while others leave totals unresolved", () => {
  assert.deepEqual(pairedBounds([[1, null, null, 0]], 0),
    { n: 1, m: 0, lo: 1, hi: 1, tight: 1, relaxed: 1 });
  assert.deepEqual(pairedBounds([[null, 1, 0, 0]], 1),
    { n: 1, m: 1, lo: 0, hi: 1, tight: null, relaxed: 1 });
  assert.deepEqual(pairedBounds(Array(3).fill([null, null, null, null]), 2),
    { n: 3, m: 2, lo: -3, hi: 3, tight: null, relaxed: null });
});

test("reject invalid rows, bits and quotas", () => {
  for (const rows of [null, {}, [], [null], [[]], [[1, 1, 1]], [Array(4)], [[1, 1, 1, 1, 1]]]) {
    assert.throws(() => pairedBounds(rows, 0), TypeError);
  }
  for (const m of [-1, 2, 0.5, NaN, Infinity, "0", null, false, undefined]) {
    assert.throws(() => pairedBounds([[0, 1, 1, 1]], m), RangeError);
  }
  for (const value of [true, false, -1, 2, 0.5, "1", undefined, NaN]) {
    assert.throws(() => pairedBounds([[0, 1, value, 1]], 1), TypeError);
  }
});

test("all one- and two-job partial ledgers agree with exhaustive completions and assignments", () => {
  const pairs = [[0, 0], [0, 1], [1, 1]];
  const full = pairs.flatMap(c => pairs.map(r => [...c, ...r]));
  const choices = new Map();
  for (let i = 0; i < 81; i++) {
    const row = Array.from({ length: 4 }, (_, j) => [0, 1, null][Math.floor(i / 3 ** j) % 3]);
    const possible = full.filter(r => row.every((v, j) => v === null || v === r[j]));
    if (possible.length) choices.set(row, possible);
    else assert.throws(() => pairedBounds([row], 0), RangeError);
  }
  assert.equal(choices.size, 64);
  let checks = 0;
  for (const first of choices.keys()) {
    for (const second of [null, ...choices.keys()]) {
      const rows = second ? [first, second] : [first];
      const n = rows.length;
      const lo = Array(n + 1).fill(Infinity);
      const hi = Array(n + 1).fill(-Infinity);
      for (const a of choices.get(first)) {
        for (const b of choices.get(second) ?? [null]) {
          const completed = [a, b];
          for (let mask = 0; mask < 2 ** n; mask++) {
            let gain = 0, m = 0;
            for (let j = 0; j < n; j++) {
              const col = (mask >> j) & 1;
              m += 1 - col;
              gain += completed[j][col] - completed[j][col + 2];
            }
            lo[m] = Math.min(lo[m], gain);
            hi[m] = Math.max(hi[m], gain);
          }
        }
      }
      const tight = lo[n] === hi[n] ? lo[n] : null;
      const relaxed = lo[0] === hi[0] ? lo[0] : null;
      for (let m = 0; m <= n; m++) {
        assert.deepEqual(pairedBounds(rows, m), { n, m, lo: lo[m], hi: hi[m], tight, relaxed });
        checks++;
      }
    }
  }
  assert.equal(checks, 12_416);
});
