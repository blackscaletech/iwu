# IWU · Inference Work Units

Research preview [v0.3.0-alpha.1](CHANGELOG.md)

**How many jobs did the AI get right within your time and cost limits?**

One unit is one assigned job that passes your check and meets every limit. Report the count alongside tokens, time and spend. Compare systems on the same workload, with the same check and limits.

Suppose four requests each have a 500 ms deadline and a $0.01 budget. Three answers are correct. One of those takes 501 ms. **Two of four jobs qualify**, or 500 per 1,000.

## Try it

Run either example from the checkout. Both read the [same four jobs](examples/jobs.jsonl) and need no third-party packages.

~~~sh
python3 examples/python_example.py
node examples/javascript_example.mjs
~~~

## Use it in your code

Copy [iwu.py](iwu.py) for Python 3.11+ or [iwu.mjs](iwu.mjs) for Node.js. Here, `support-v1` identifies the jobs and their pass criteria. `agent-v3` identifies the system being tested.

~~~python
from iwu import Outcomes

jobs = Outcomes("support-v1", "agent-v3", limits={"latency_ms": 500, "cost_usd": 0.01})
jobs.record(True, {"latency_ms": 405, "cost_usd": 0.008})
print(jobs.report()["qualified"])  # 1
~~~

~~~js
import { Outcomes } from "./iwu.mjs";

const jobs = new Outcomes("support-v1", "agent-v3", {
  limits: { latency_ms: 500, cost_usd: 0.01 }
});
jobs.record(true, { latency_ms: 405, cost_usd: 0.008 });
console.log(jobs.report().qualified);  // 1
~~~

Reuse the recorder. Call `record` once per job with the final verdict and total usage, including retries. Each call counts. To catch duplicates and missing jobs, [check a log against the assignment list](SPECIFICATION.md#check-a-log).

With [five assignments](examples/assigned.txt) and four recorded results, the log checker reports **2 to 3 qualifying jobs out of 5** (400 to 600 per 1,000). The fifth job could go either way.

[Specification](SPECIFICATION.md) · [Compare two systems](SPECIFICATION.md#compare-two-systems) · [OpenTelemetry and Prometheus](docs/telemetry.md) · [Tests](VALIDATION.md) · [S20 compatibility](CHANGELOG.md#existing-s20-users) · [MIT license](LICENSE)
