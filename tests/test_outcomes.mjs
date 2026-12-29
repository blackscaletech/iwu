import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";

import { Outcomes, merge, pairedBounds } from "../iwu.mjs";

const limits = { latency_ms: 500, cost_usd: 0.01 };
const digest = "91b8c638ccde45744ca6571a1c5f6882ab884e8602465a793308de52b8d20726";
const make = () => new Outcomes("support-v1", "agent-v3", { limits });

test("the nine cells distinguish known misses from missing evidence", () => {
  const out = make();
  const expected = [
    ["qualified", "missed", "unknown"],
    ["missed", "missed", "missed"],
    ["unknown", "missed", "unknown"],
  ];
  for (const [index, verdict] of [true, false, null].entries()) {
    // Equality meets both limits. An overrun wins even with another reading missing.
    assert.equal(out.record(verdict, limits), expected[index][0]);
    assert.equal(out.record(verdict, { cost_usd: null, latency_ms: 501 }), expected[index][1]);
    assert.equal(out.record(verdict, { cost_usd: 0 }), expected[index][2]);
  }
  assert.deepEqual(out.report(), {
    profile: "iwu.outcomes/1-draft", contract: "support-v1", system: "agent-v3",
    limits, limits_id: digest,
    counts: {
      "pass.met": 1, "pass.exceeded": 1, "pass.unknown": 1,
      "fail.met": 1, "fail.exceeded": 1, "fail.unknown": 1,
      "unknown.met": 1, "unknown.exceeded": 1, "unknown.unknown": 1,
    },
    jobs: 9, passed: 3, qualified: 1, missed: 5, unknown: 3,
    per_1000: null, lower_per_1000: 1 / 9 * 1000, upper_per_1000: 4 / 9 * 1000,
  });
});

test("no limits, no jobs, and unknown verdicts are distinct cases", () => {
  const out = new Outcomes("1", "B");
  const empty = out.report();
  assert.equal(empty.limits_id, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  assert.equal(empty.per_1000, null);
  assert.equal(empty.lower_per_1000, null);
  assert.equal(empty.upper_per_1000, null);
  assert.equal(out.record(true, { optional: null }), "qualified");
  assert.equal(out.record(false), "missed");
  assert.equal(out.report().per_1000, 500);
  assert.equal(out.record(null), "unknown");
  assert.equal(out.report().counts["unknown.met"], 1);
  assert.equal(out.report().per_1000, null);
  assert.equal(empty.jobs, 0);
  assert.equal(empty.counts["pass.met"], 0);
});

test("limits and reports are snapshots, including canonical zero", () => {
  const caps = { cost_usd: -0 };
  const out = new Outcomes("x", "y", { limits: caps, meter: null });
  caps.cost_usd = 1;
  const before = out.report();
  assert.equal(before.limits.cost_usd, 0);
  assert.equal(before.limits_id, "8e683bdc31740117ef694e9cf1b6113acef03244249390add46e6fa7c73267be");
  before.limits.cost_usd = 2;
  before.counts["pass.met"] = 99;
  assert.equal(out.record(true, { cost_usd: Number.MIN_VALUE }), "missed");
  assert.equal(out.record(true, { cost_usd: 0 }), "qualified");
  assert.equal(out.report().qualified, 1);
  assert.equal(out.report().limits.cost_usd, 0);
});

test("resource named constructor never picks up inherited values", () => {
  const caps = Object.assign(Object.create(null), { constructor: 1 });
  const out = new Outcomes("x", "y", { limits: caps });
  assert.equal(out.record(true, {}), "unknown");
  assert.equal(out.record(true, caps), "qualified");
  assert.equal(out.record(true, { constructor: 2 }), "missed");
  assert.deepEqual(merge([out.report()]), out.report());
});

test("invalid identifiers, options, verdicts and amounts cannot contribute jobs", () => {
  for (const id of ["", "a".repeat(97), "x\n", "é", ".test", "one two", 1, false, null]) {
    assert.throws(() => new Outcomes(id, "x"));
    assert.throws(() => new Outcomes("x", id));
  }
  const max = Number.MAX_SAFE_INTEGER;
  const out = new Outcomes("A".repeat(96), "A_1:/.a-b", { limits: { a: max - 1 } });
  for (const obj of [null, false, [], new Map(), { typo: true }, { [Symbol()]: 0 }]) {
    assert.throws(() => new Outcomes("x", "y", obj));
  }
  for (const obj of [null, [], Object.create({ a: 1 }), new Date(), { "x\n": 0 },
    { A: 0 }, { "9": 0 }, { a: undefined }, { a: -1 }, { a: NaN }, { a: Infinity },
    { a: "1" }, { a: false }, { a: max + 1 }, { ["a".repeat(65)]: 0 }, { a: max, extra: -1 }]) {
    assert.throws(() => new Outcomes("x", "y", { limits: obj }));
    assert.throws(() => out.record(false, obj));
  }
  for (const cap of [null, max]) assert.throws(() => new Outcomes("x", "y", { limits: { a: cap } }));
  for (const verdict of [1, 0, "true", undefined, {}]) assert.throws(() => out.record(verdict));
  assert.throws(() => out.record());
  assert.throws(() => out.record(true, {}, "job-id"));
  assert.equal(out.report().jobs, 0);
  assert.equal(out.record(true, { a: max, ["a".repeat(64)]: 0 }), "missed");
  assert.equal(out.record(true, { a: null }), "unknown");
});

test("merge adds disjoint counts and recomputes rates independently of shard size", () => {
  const all = make();
  const shards = [make(), make(), make()];
  for (const [i, verdict] of [true, true, false, false, null, true, null].entries()) {
    const usage = i % 2 ? limits : {};
    all.record(verdict, usage);
    shards[i % 3].record(verdict, usage);
  }
  const [a, b, c] = shards.map((out) => out.report());
  assert.deepEqual(merge([a, b, c, make().report()]), all.report());
  assert.deepEqual(merge([merge([b, c]), a]), all.report());
  const merged = merge([a]);
  merged.counts["pass.unknown"] = 0;
  merged.limits.cost_usd = 1;
  assert.deepEqual(a, shards[0].report());
});

test("merge rejects malformed, internally inconsistent or incompatible snapshots", () => {
  const out = make();
  out.record(true, limits);
  const r = out.report();
  for (const reports of [[], r, null, [null], [r, new Outcomes("support-v1", "agent-v3").report()]]) {
    assert.throws(() => merge(reports));
  }
  for (const patch of [
    { profile: "wrong" }, { system: "other" }, { contract: "other" }, { extra: 0 },
    { limits: {} }, { limits_id: "" }, { counts: {} }, { counts: { ...r.counts, extra: 0 } },
    { jobs: 0 }, { passed: 0 }, { qualified: 0 }, { missed: 1 }, { unknown: 1 },
    { per_1000: null }, { lower_per_1000: NaN }, { upper_per_1000: 1000 - 2e-9 },
  ]) assert.throws(() => merge([r, { ...r, ...patch }]));
  for (const n of [-1, 0.5, true, Number.MAX_SAFE_INTEGER + 1]) {
    assert.throws(() => merge([{ ...r, counts: { ...r.counts, "pass.met": n } }]));
  }
  assert.deepEqual(merge([{ ...r, per_1000: 1000 - 1e-10 }]), r);
  const missed = new Outcomes("a", "b");
  missed.record(false);
  const impossible = missed.report();
  impossible.counts["fail.met"] = 0;
  impossible.counts["fail.exceeded"] = 1;
  assert.throws(() => merge([impossible]));
});

test("the total cannot overflow across valid shards", () => {
  const out = make();
  out.record(false);
  const huge = out.report();
  huge.jobs = huge.missed = huge.counts["fail.unknown"] = Number.MAX_SAFE_INTEGER;
  assert.deepEqual(merge([huge]), huge);
  assert.throws(() => merge([huge, out.report()]), RangeError);
  assert.throws(() => merge([{ ...huge, per_1000: -1e-12 }]));
});

test("rounding at large job counts cannot push perfect rates above 1000", () => {
  const out = make();
  out.record(true, limits);
  const r = out.report();
  r.jobs = r.passed = r.qualified = r.counts["pass.met"] = 9007199254740160;
  assert.deepEqual(merge([r]), r);
  assert.throws(() => merge([{ ...r, per_1000: 1000.0000000000001 }]));
});

test("one counter, one add per valid job, bounded attributes and local export errors", () => {
  const calls = [];
  const meter = {
    createCounter(...args) {
      calls.push(args);
      return { add(...values) {
        calls.push(values);
        if (calls.length === 2) throw new Error("offline");
      } };
    },
  };
  const out = new Outcomes("x", "y", { limits, meter });
  assert.throws(() => out.record(true, { extra: -1 }));
  assert.equal(out.record(null, { latency_ms: 1234 }), "missed");
  assert.equal(out.record(true, limits), "qualified");
  const attrs = { "iwu.contract": "x", "iwu.system": "y", "iwu.limits.id": digest };
  assert.deepEqual(calls, [
    ["iwu.job.count", { unit: "{job}", description: "Terminal jobs by verifier result and resource limits." }],
    [1, { ...attrs, "iwu.verdict": "unknown", "iwu.budget": "exceeded" }],
    [1, { ...attrs, "iwu.verdict": "pass", "iwu.budget": "met" }],
  ]);
  assert.equal(out.exportErrors, 1);
  assert.equal(out.report().jobs, 2);
  assert.ok(!Object.hasOwn(out.report(), "exportErrors"));
  for (const bad of [false, {}, { createCounter() {} }, { createCounter: () => ({ add: 1 }) }]) {
    assert.throws(() => new Outcomes("x", "y", { meter: bad }));
  }
});

test("portable conformance vectors", () => {
  const url = new URL("../validation/outcomes-vectors.json", import.meta.url);
  const fixture = JSON.parse(readFileSync(url, "utf8"));
  for (const item of fixture.reports) {
    const out = new Outcomes(fixture.contract, fixture.system, {limits:item.limits});
    assert.deepEqual(item.records.map(row => out.record(...row)),item.states);
    assert.deepEqual(out.report(),item.expected);
    assert.deepEqual(merge([item.expected]),item.expected);
  }
  for (const item of fixture.paired) assert.deepEqual(pairedBounds(item.rows,item.m),item.expected);
});
