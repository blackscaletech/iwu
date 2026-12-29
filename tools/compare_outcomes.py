"""Reproducible cross-language report and bounds exchange. No external packages."""
import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from iwu import Outcomes, merge, paired_bounds


def main():
    if not __debug__:
        raise RuntimeError("run with assertions enabled")
    rng = random.Random(5018)
    examples = []
    count = 0
    for i in range(250):
        caps = {key: rng.choice([0, 0.01, 2**-52, 1, rng.random(), 500, 2**53 - 2])
                for key in ["constructor","latency_ms","cost_usd","tokens"][:i % 5]}
        outputs = [Outcomes("test-1", "v1", limits=caps) for _ in range(3)]
        jobs = []
        for j in range(i % 23):
            verdict = rng.choice([True, False, None])
            usage = {k: rng.choice([v, None, 0, v+1, 2**53 - 1]) for k,v in caps.items()
                     if rng.random() > 0.1}
            result = outputs[j % 3].record(verdict, usage)
            jobs.append([verdict, usage, result])
            count += 1
        reports = [out.report() for out in outputs]
        examples.append([caps,jobs,reports])
    variants = [(a,b) for a in (0,1,None) for b in (0,1,None) if (a,b)!=(1,0)]
    ledgers = []
    for n in range(1,26):
        rows = [rng.choice(variants)+rng.choice(variants) for _ in range(n)]
        ledgers.append([rows, [paired_bounds(rows,m) for m in range(n+1)]])
    # Node reconstructs every outcome and ingests each Python snapshot. Then Python
    # validates the merged Node reports, including JSON round trips in both directions.
    js = """
import { readFileSync } from "node:fs";
import { deepStrictEqual as equal } from "node:assert";
import { Outcomes, merge, pairedBounds } from "./iwu.mjs";
const [cases, ledgers] = JSON.parse(readFileSync(0,"utf8"));
for (const [rows, expected] of ledgers) {
  expected.forEach((value,m) => equal(pairedBounds(rows,m),value));
}
const results = cases.map(([limits, jobs, snapshots]) => {
  const parts = snapshots.map(() => new Outcomes("test-1","v1",{limits}));
  jobs.forEach(([v,r,s],i) => equal(parts[i % 3].record(v,r),s));
  const local = parts.map(o => o.report());
  equal(local,snapshots);
  equal(merge(local),merge(snapshots));
  return merge(local.reverse());
});
console.log(JSON.stringify(results));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", js], cwd=ROOT,
                            input=json.dumps([examples,ledgers]), stdout=subprocess.PIPE,
                            text=True, check=True)
    for case, report in zip(examples, json.loads(result.stdout), strict=True):
        assert merge([report]) == merge(case[2])
    print(json.dumps(dict(jobs=count, reports=len(examples)*3, merges=len(examples),
                          paired_quotas=sum(len(b) for _, b in ledgers))))


if __name__ == "__main__":
    main()
