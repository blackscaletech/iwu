import { readFileSync } from "node:fs";
import { Outcomes } from "../iwu.mjs";

const jobs = new Outcomes("support-v1", "agent-v3", {
  limits: { latency_ms: 500, cost_usd: 0.01 },
});
const source = readFileSync(new URL("./jobs.jsonl", import.meta.url), "utf8");
for (const line of source.trim().split("\n").filter(Boolean)) {
  const job = JSON.parse(line);
  jobs.record(job.accepted, job.resources);
}

const report = jobs.report();
if (report.per_1000 === null) {
  console.log(`${report.qualified} confirmed, ${report.unknown} unknown, ${report.jobs} total`);
} else {
  console.log(`${report.qualified} of ${report.jobs} jobs qualified (${report.per_1000} per 1,000)`);
}
