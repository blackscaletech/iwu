# IWU · Inference Work Units

IWU is an open way to measure how much work an AI system gets done for the time and money you spend.

**One Inference Work Unit (IWU) is one task completed correctly within the limits you set.** A task can involve several model calls and retries. Count the result once and include every attempt in the cost.

This repository contains the [counting rules](SPECIFICATION.md) and [Python and JavaScript examples](#try-the-four-tickets).

## How IWU works

Imagine you're choosing an AI system to route support tickets. You give it four tickets with known destinations. Each ticket earns one IWU if it reaches the right team in **500 milliseconds or less** and costs **at most one cent**.

| Ticket | Right team? | Time | Cost | Result |
| --- | --- | ---: | ---: | --- |
| 1 | Yes | 405 ms | $0.008 | 1 IWU |
| 2 | Yes | 500 ms | $0.010 | 1 IWU |
| 3 | No | 409 ms | Unknown | 0 IWU, wrong team |
| 4 | Yes | 501 ms | $0.005 | 0 IWU, late |

The system routed three tickets correctly. Two also met both limits. **That's 2 IWU from 4 tickets**, a 50% success rate under these rules. IWU reports that rate as 500 per 1,000 assigned tasks.

Ticket 3 went to the wrong team, so it earns zero even though its price is missing. The total bill is still unknown.

## Why report IWU alongside tokens?

Two systems can use the same number of tokens and get different numbers of tasks right. Dividing total tokens by IWU tells you how many tokens you spent per qualifying task. You can do the same with dollars or energy, even for models that use no tokens.

**Cost per IWU = total cost of all attempts ÷ number of qualifying tasks**

Suppose two systems each spend $8 on the same 1,000 tickets. At 800 IWU, the first costs **one cent per qualifying ticket**. At 400 IWU, the second costs **two cents**. This average includes money spent on failed and late attempts, so it can exceed the one-cent limit for an individual ticket.

If the total cost or final count is unknown, or zero tasks qualify, leave cost per IWU blank.

For a fair comparison, use the same tasks, checks and limits. IWU counts each qualifying task equally. A ticket and a software fix can each earn one IWU in separate tests, even though they take different amounts of work.

## Try the four tickets

Run either example from the repository root. Both read the [four records above](examples/jobs.jsonl) and need no third-party packages.

~~~sh
python3 examples/python_example.py
node examples/javascript_example.mjs
~~~

Both print `2 of 4 jobs qualified (500 per 1,000)`.

## Use IWU in your code

Copy [iwu.py](iwu.py) for Python 3.11+ or [iwu.mjs](iwu.mjs) for Node.js. Your application checks each result and supplies the time and cost. Here, `support-v1` identifies the tickets and the routing check. `agent-v3` identifies the system being tested.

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

Reuse the recorder. Call `record` once per assigned task, including failures, with the final verdict and total usage across all attempts. Each call counts.

To catch duplicate or missing results, [check the log against an assignment list](SPECIFICATION.md#check-a-log). If [five tickets were assigned](examples/assigned.txt) and only the four above have results, the fifth could still qualify. That gives **2 to 3 IWU out of 5**, or 400 to 600 per 1,000.

Research preview [v0.3.0-alpha.1](CHANGELOG.md) · [Specification](SPECIFICATION.md) · [Compare two systems](SPECIFICATION.md#compare-two-systems) · [OpenTelemetry and Prometheus](docs/telemetry.md) · [Tests](VALIDATION.md) · [S20 compatibility](CHANGELOG.md#existing-s20-users) · [MIT license](LICENSE)
