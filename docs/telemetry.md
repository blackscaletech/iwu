# OpenTelemetry integration

Create one recorder for each stable combination of workload contract, system and limits. Give it a Meter from your configured application. Reuse it for every job. The library has no SDK dependency and never installs a global provider, exporter or background thread. Without an active SDK the OpenTelemetry API may be a no-op. The local report still works.

## Python

~~~python
from opentelemetry import metrics
from iwu import Outcomes

jobs = Outcomes(
    "support-v1", "agent-v3",
    limits={"latency_ms": 500, "cost_usd": 0.01},
    meter=metrics.get_meter("iwu.outcomes", "1-draft"),
)

# At the terminal boundary, after verification and all retries
jobs.record(True, {"latency_ms": 405, "cost_usd": 0.008})
~~~

## Node.js

~~~js
import { metrics } from "@opentelemetry/api";
import { Outcomes } from "./iwu.mjs";

const jobs = new Outcomes("support-v1", "agent-v3", {
  limits: { latency_ms: 500, cost_usd: 0.01 },
  meter: metrics.getMeter("iwu.outcomes", "1-draft"),
});

jobs.record(true, { latency_ms: 405, cost_usd: 0.008 });
~~~

The application owns collection, flushing and shutdown. You can pass a meter obtained from a provider directly. For setup see the OpenTelemetry [Python](https://opentelemetry.io/docs/languages/python/instrumentation/) and [JavaScript](https://opentelemetry.io/docs/languages/js/instrumentation/) guides.

## Metric contract

One synchronous monotonic Counter named `iwu.job.count` with unit `{job}` increments by one for each accepted input record. A failed job is still a record. This is a custom IWU convention. It uses the [OpenTelemetry naming guidance](https://opentelemetry.io/docs/specs/semconv/general/naming/) and [metric unit conventions](https://opentelemetry.io/docs/specs/semconv/general/metrics/). Keep existing [GenAI call metrics](https://github.com/open-telemetry/semantic-conventions-genai) for token and duration measurements.

| Attribute | Meaning |
|---|---|
| `iwu.contract` | Versioned workload, verifier and accounting policy |
| `iwu.system` | Versioned measured configuration |
| `iwu.limits.id` | Deterministic digest of the exact caps |
| `iwu.verdict` | pass, fail, unknown |
| `iwu.budget` | met, exceeded, unknown |

There are at most nine attribute combinations per contract, system and limits within one resource and instrumentation scope. Keep the list of contracts, system versions and limit profiles small. Store the mapping to actual caps in a versioned configuration or a local report. Never use job IDs, individual users, prompts, outputs, per-job thresholds or prices as labels. The host SDK can add resource metadata or exemplars. Review those separately.

## Query the results

Use the same contract, system, limits digest, profile version, deployment and time window. Keep counter streams separated by instance until resets are handled. Compute the following over comparable jobs.

| Count | Select |
|---|---|
| All jobs | All nine cells |
| Guaranteed qualifying | Verdict pass and budget met |
| Possibly qualifying, including guaranteed | Verdict pass or unknown and budget met or unknown |

Divide the last two by all jobs and multiply by 1,000. Keep both values if they differ. No observations means no rate. With delta temporality, sum disjoint intervals. With cumulative temporality, difference snapshots within each stream, accounting for resets. Adding snapshots of 9, 18 and 18 for the same uninterrupted process would falsely report 45 jobs when 18 were observed. See the [metrics data model](https://opentelemetry.io/docs/specs/otel/metrics/data-model/).

## Prometheus

The [recording rules and tests](../examples/prometheus/README.md) target the exporter name `iwu_job_count_total` and underscore-normalized attributes. Inspect an actual scrape first because naming is configurable. The rules produce `iwu:lower_per_1000:rate5m` and `iwu:upper_per_1000:rate5m`. Each estimates a rolling rate. Use reconciled assignment logs for exact counts.

## Delivery limits

An invalid record raises before counting. A synchronous counter update exception leaves the job in the local report and increments `export_errors` in Python or `exportErrors` in Node. Avoid retrying the job record. Asynchronous delivery failures, dropped attributes, missing spans, complete target loss and duplicate submissions require separate monitoring. Compare terminal IDs against the original assignment list and monitor the exporter and Collector. The recorder does not infer job failures from sampling or missing telemetry.
