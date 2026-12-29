# IWU specification

**Profile** `iwu.outcomes/1-draft` · [Python](iwu.py) · [Node](iwu.mjs) · [Schema](schema/iwu-outcomes.schema.json) · [Telemetry](docs/telemetry.md)

A job qualifies when it passes the declared check and meets every resource limit. One qualifying job counts as one unit within that workload. Report the count and the rate per 1,000 assigned jobs.

## Define the measurement

- Give each workload and verifier a fixed contract ID. Document the job boundary, task mix, timeout handling, resource units, rounding and measurement period. Change the ID if the check or workload changes.
- Name each measured system configuration, including its tools and retry policy. Compare systems on the same jobs under the same rules.
- Count each assignment once, including failures and timeouts. Include all retries. Measure elapsed time across the job and keep actual cost separate from estimates.
- Keep resource totals alongside the report. The recorder checks inclusive limits on completed jobs. It does not enforce a spending cap or sum resource use.

## Count each job

Pass true, false or null (unobserved) as the verifier result. Any known excess establishes an overrun even if another value is missing. In the absence of an excess, missing required measurements make the budget unknown. With no caps every job meets the budget. Extra measurements are validated and ignored.

| Verifier and budget | Met | Exceeded | Unknown |
|---|---|---|---|
| Pass | Qualified | Missed | Unknown |
| Fail | Missed | Missed | Missed |
| Unknown | Unknown | Missed | Unknown |

An unsuccessful job with missing cost is a known miss. Its cost remains missing for financial reporting. A passed job with missing required cost is unresolved unless it exceeded another limit.

Keep all nine nonnegative integer counts. The keys are the dot-separated combinations of `pass`, `fail`, `unknown` and `met`, `exceeded`, `unknown`, as in `pass.met`. The fields below are derived.

* N = jobs = sum of all cells. Passed = sum of the pass row.
* Q = qualified = pass.met.
* U = unknown = pass.unknown + unknown.met + unknown.unknown.
* M = missed = N − Q − U.

For nonempty ledgers, publish

    lower_per_1000 = (Q / N) × 1000
    upper_per_1000 = ((Q + U) / N) × 1000
    per_1000       = lower_per_1000 if U = 0, otherwise null

For N = 0 all three rates are null. Counts are authoritative. Display rounding can make two different endpoints look identical. A report with U > 0 must still withhold its point rate.

**Why these bounds are exact.** Q jobs already satisfy both conditions. Every known miss fails at least one. Each of the U remaining jobs can independently be made to pass or fail if no other information links the missing values. For any integer k from 0 through U, resolve k as successes and the rest as misses. The attainable total is Q+k. Thus the interval is sharp under the stated information. Known constraints across jobs may narrow it. Resolving a missing observation consistently can only shrink the range. The range covers the recorded jobs. It carries no statistical confidence level.

## Interchange and aggregation

Implementers in other languages can use the [portable input and output fixtures](validation/outcomes-vectors.json). Use the top-level contract and system for every report, replay each pair of verdict and resources, then check the states and report against the expected values. The [JSON Schema](schema/iwu-outcomes.schema.json) checks structure. Call `merge([report])` to verify internal identities and normalize derived values. This does not authenticate a source. The profile fixes these wire rules.

- Contract and system IDs match `[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}` in full. Resource names match `[a-z][a-z0-9_]{0,63}` in full. JSON keys must be unique. Booleans, numeric strings, negative values and nonfinite numbers are invalid measurements. A missing resource may be omitted or null.
- Resource values are finite binary64 numbers from zero through 2^53−1. Caps are strictly below that maximum so an unknown value can lie on either side. Normalize negative zero to zero. Compare the represented values directly. Use scaled integer amounts for exact accounting.
- Compute `limits_id` by sorting the limit keys in ASCII order. For each key append its name, an equals sign, the 16 lowercase hexadecimal digits of the big-endian binary64 value and one LF byte. Hash the concatenated ASCII bytes with SHA-256. With no caps hash the empty byte string. The limits `{"latency_ms":500,"cost_usd":0.01}` have digest `91b8c638ccde45744ca6571a1c5f6882ab884e8602465a793308de52b8d20726`.
- The profile, contract, system, limits and digest must agree. Count fields are integers from 0 through 2^53−1 inclusive, including merged N. Require exact counts, the specified nulls and derived rates in [0,1000] within absolute tolerance 10⁻⁹. Reject other fields. Compare exact fractions using the counts when a decision depends on fine differences.
- Use `merge([report_a, report_b])` for disjoint sets of jobs. Add the nine cells and recompute the report. Never sum cumulative snapshots from the same recorder. Addition is associative and commutative within range. This gives the job-weighted rate even with unequal shard sizes. Averaging shard rates equally overweights small shards. The disjointness condition is essential. Aggregates cannot detect duplicate job submissions.

## Check a log

Run from the repository root. To install the Python command locally, use `python3 -m pip install .`.

~~~sh
python3 iwu_report.py examples/jobs.jsonl --contract support-v1 --system agent-v3 \
  --limit latency_ms=500 --limit cost_usd=0.01 --manifest examples/assigned.txt
~~~

The [assignment list](examples/assigned.txt) contains five IDs. The [log](examples/jobs.jsonl) contains four results. Two jobs qualify, two miss and one is unknown. The report gives 400 to 600 per 1,000 and sets `per_1000` to null.

The command reads UTF-8 JSON Lines or stdin. After installation use `iwu-report` in place of `python3 iwu_report.py`. Each line has `episode_id`, `accepted` and optionally `resources`. The identifier is a nonempty NFC string with no outer whitespace or control characters. A supplied manifest lists one such assigned ID per line. The command rejects duplicate keys, invalid rows, duplicate IDs and unexpected jobs. Missing manifest jobs are included as unknown verdicts with no measurements. Without a manifest the denominator includes only recorded rows. The CLI keeps IDs in memory. Streaming `record()` keeps just the counts and requires upstream de-duplication and reconciliation.

## Compare two systems

Suppose exactly m of N jobs face tighter limits, but you do not know which ones. Apply the same assignment to both systems. Check each recorded job against both sets of limits without changing its output or resource use. Each row contains A tight, A relaxed, B tight and B relaxed, each 0, 1 or null. Tight success implies relaxed success. Validate the assignment manifest and pair IDs before constructing rows. The nine counters alone cannot recover overlap.

~~~python
from iwu import paired_bounds

jobs = [[0,1,0,0], [0,1,0,0], [1,1,0,1], [1,1,0,1], [0,0,1,1]]
print(paired_bounds(jobs, 2))  # n=5, m=2, lo=-1, hi=3, tight=1, relaxed=1
~~~

Node exports `pairedBounds` from `./iwu.mjs`. Results are counts of A minus B. Here A wins by one when all jobs face the same limits. At a quota of two, A can lose by one or win by three.

With complete observations let R be the all-relaxed gain. Count each job's change on tightening, the tight gain minus relaxed gain. Nesting makes each change −1, 0 or +1. Let d and u count negative and positive changes. Then

    lo = R − min(m,d) + max(0,m+u−N)
    hi = R + min(m,u) − max(0,m+d−N)

Taking the smallest m changes gives the minimum, and the largest m changes give the maximum. Equivalently subtract the number of jobs on which both systems lose a success from each system's individual drop count to recover d and u. That overlap is one extra number per pair of systems and limits when separate totals already exist.

For missing flags, possible completions for each system are a subset of the ordered chain 00, 01, 11. Using A's smallest and B's largest feasible pair minimizes the gain for every assignment simultaneously. Use the opposite extremes to maximize it. Apply the formula separately to these completions. An unresolved all-tight or all-relaxed total is null. Always retain both endpoints. Intermediate integers may be unattainable.

Sharpness assumes arbitrary shared assignments at the given quota and no further constraints on unknown flags. Group deadlines, linked unknowns or fixed customer classes can narrow the attainable set. A known assignment should be measured directly. The counterfactual range gives no probability or confidence level for a reversal.
