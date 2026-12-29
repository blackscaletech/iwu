"""Count the four jobs in jobs.jsonl using the local reference implementation."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iwu import Outcomes

jobs = Outcomes("support-v1", "agent-v3", limits={"latency_ms": 500, "cost_usd": 0.01})
with Path(__file__).with_name("jobs.jsonl").open(encoding="utf-8") as source:
    for line in source:
        job = json.loads(line)
        jobs.record(job["accepted"], job.get("resources", {}))

report = jobs.report()
if report["per_1000"] is None:
    print(f"{report['qualified']} confirmed, {report['unknown']} unknown, {report['jobs']} total")
else:
    print(f"{report['qualified']} of {report['jobs']} jobs qualified ({report['per_1000']:g} per 1,000)")
