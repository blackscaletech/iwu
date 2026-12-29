from concurrent.futures import ThreadPoolExecutor
import io
import json
from itertools import product
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from iwu import Outcomes, merge, paired_bounds
from iwu_report import aggregate

CAPS = {"latency_ms": 500, "cost_usd": 0.01}
ID = "91b8c638ccde45744ca6571a1c5f6882ab884e8602465a793308de52b8d20726"
ROOT = Path(__file__).resolve().parents[1]


def start(**opts):
    return Outcomes("support-v1", "agent-v3", limits=CAPS, **opts)


class OutcomesTests(unittest.TestCase):
    def test_public_vectors(self):
        fixture = json.loads((ROOT/"validation/outcomes-vectors.json").read_text())
        for case in fixture["reports"]:
            out = Outcomes(fixture["contract"], fixture["system"], limits=case["limits"])
            self.assertEqual([out.record(*row) for row in case["records"]], case["states"])
            self.assertEqual(out.report(), case["expected"])
            self.assertEqual(merge([case["expected"]]), case["expected"])
        for case in fixture["paired"]:
            self.assertEqual(paired_bounds(case["rows"],case["m"]), case["expected"])

    def test_all_cells(self):
        out = start()
        for verdict, expected in [
            (True, ["qualified", "missed", "unknown"]),
            (False, ["missed"] * 3),
            (None, ["unknown", "missed", "unknown"]),
        ]:
            resources = [CAPS, {"cost_usd": 0.011}, {"cost_usd": 0.01}]
            self.assertEqual([out.record(verdict, r) for r in resources], expected)
        r = out.report()
        self.assertEqual(r["limits_id"], ID)
        self.assertEqual(list(r["counts"].values()), [1] * 9)
        self.assertEqual((r["jobs"], r["passed"], r["qualified"], r["missed"], r["unknown"]),
                         (9, 3, 1, 5, 3))
        self.assertIsNone(r["per_1000"])
        self.assertEqual((r["lower_per_1000"], r["upper_per_1000"]), (1/9*1000, 4/9*1000))

    def test_all_completions_up_to_four_jobs(self):
        # One representative per cell. Resolve every missing observation
        # both ways and count successes directly, independently of the report.
        cells = list(product((True, False, None), (0, 1, None)))
        def completions(verdict, cost):
            return [int(v and c <= 0) for v in ([True, False] if verdict is None else [verdict])
                    for c in ([0, 1] if cost is None else [cost])]

        possible = {cell: completions(*cell) for cell in cells}
        for n in range(5):
            for jobs in product(cells, repeat=n):
                out = Outcomes("test", "system", limits={"cost": 0})
                for verdict, cost in jobs:
                    out.record(verdict, {"cost": cost})
                totals = {sum(row) for row in product(*(possible[job] for job in jobs))}
                r = out.report()
                self.assertEqual(set(range(r["qualified"], r["qualified"] + r["unknown"] + 1)), totals)
                lo = min(totals) / n * 1000 if n else None
                hi = max(totals) / n * 1000 if n else None
                self.assertEqual((r["lower_per_1000"], r["upper_per_1000"]), (lo, hi))
                self.assertEqual(r["per_1000"], lo if lo == hi else None)

    def test_empty_and_unknown(self):
        out = Outcomes("x", "y")
        for key in ("per_1000", "lower_per_1000", "upper_per_1000"):
            self.assertIsNone(out.report()[key])
        self.assertEqual(out.record(True), "qualified")
        self.assertEqual(out.record(False), "missed")
        self.assertEqual(out.report()["per_1000"], 500)
        self.assertEqual(out.record(None), "unknown")

    def test_rounding_and_copy(self):
        caps = {"cost": -0.0}
        out = Outcomes("x", "y", limits=caps)
        caps["cost"] = 100
        r = out.report()
        r["limits"]["cost"] = 40
        r["counts"]["pass.met"] = 29
        self.assertEqual(out.record(True, {"cost": math.nextafter(0,1)}), "missed")
        self.assertEqual(out.report()["jobs"], 1)
        self.assertEqual(out.report()["limits"], {"cost": 0})

    def test_bad_input_does_not_commit(self):
        out = start()
        for verdict in (1, "ok", [], object()):
            with self.assertRaises(ValueError):
                out.record(verdict)
        for x in (None, 0, [], {"x": -1}, {"x": True}, {"a": 2**53},
                  {"x": math.nan}, {"x": math.inf}, {"x": "5"}, {"A": 3}, {"x\n": 1}):
            with self.assertRaises(ValueError):
                out.record(False, x)
            with self.assertRaises(ValueError):
                Outcomes("x", "y", limits=x)
        for cap in (None, 2**53-1):
            with self.assertRaises(ValueError):
                Outcomes("x", "y", limits={"cost": cap})
        for name in ("", "a\n", "a"*97, ".", None, "a b"):
            with self.assertRaises(ValueError):
                Outcomes(name, "sys")
        self.assertEqual(out.report()["jobs"], 0)

    def test_merge_counts_instead_of_averaging_rates(self):
        a, b = start(), start()
        a.record(False)
        for _ in range(9):
            b.record(True, CAPS)
        r = merge([a.report(), b.report()])
        self.assertEqual(r["per_1000"], 900)
        self.assertEqual(merge([start().report(), r]), r)
        self.assertEqual(merge([b.report(), a.report()]), r)
        for changes in ({"profile":"new"}, {"contract":"other"}, {"system":"other"},
                        {"jobs":True}, {"per_1000": None}, {"limits_id":"changed"}, {"limits":{}},
                        {"passed":-1}, {"counts":{}}, {"unknown":1}, {"extra":10}):
            with self.assertRaises(ValueError):
                merge([r, {**r, **changes}])
        with self.assertRaises(ValueError):
            merge([])
        with self.assertRaises(ValueError):
            merge([r, Outcomes("support-v1", "agent-v3", limits={"cost_usd": 0.02}).report()])

    def test_impossible_summary_and_large_counts(self):
        out = Outcomes("x", "y")
        out.record(True)
        r = out.report()
        r["jobs"] = r["passed"] = r["qualified"] = r["counts"]["pass.met"] = 9007199254740160
        self.assertEqual(merge([r]), r)
        with self.assertRaises(OverflowError):
            merge([r, r])
        r = out.report()
        r["counts"]["pass.met"] = 0
        r["counts"]["pass.exceeded"] = 1
        r.update(qualified=0, missed=1, per_1000=0, lower_per_1000=0, upper_per_1000=0)
        with self.assertRaises(ValueError):
            merge([r])

    def test_meter_and_delivery_failure(self):
        meter = Mock()
        counter = meter.create_counter.return_value
        out = start(meter=meter)
        out.record(True, {**CAPS, "debug": 21})
        meter.create_counter.assert_called_once_with(
            "iwu.job.count", unit="{job}", description="Terminal jobs by verifier result and resource limits.")
        counter.add.assert_called_once_with(1, {"iwu.contract": "support-v1", "iwu.system":"agent-v3",
            "iwu.limits.id": ID, "iwu.verdict":"pass", "iwu.budget":"met"})
        counter.add.side_effect = RuntimeError("test")
        out.record(False)
        self.assertEqual((out.report()["jobs"], out.export_errors), (2, 1))
        with self.assertRaises(TypeError):
            start(meter=object())

    def test_concurrent_accounting(self):
        out = start()
        def record_many(_):
            for _ in range(500):
                out.record(True, CAPS)
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(record_many, range(8)))
        self.assertEqual(out.report()["qualified"], 4000)

    def test_cli_missing_job(self):
        with (ROOT/"examples/jobs.jsonl").open() as source:
            r, missing = aggregate(source, contract="support-v1", system="agent-v3",
                                   limits=CAPS, manifest=ROOT/"examples/assigned.txt")
        self.assertEqual((r["jobs"], r["qualified"], r["missed"], missing), (5,2,2,1))
        self.assertEqual((r["per_1000"],r["lower_per_1000"],r["upper_per_1000"]), (None,400,600))

    def test_cli_ledger_checks(self):
        line = '{"episode_id":"x","accepted":true}\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"ids.txt"
            for ids, source in (("x\nx",line),("y",line),("x",line*2),("x","{}"),
                                ("x",line.replace('true','true,"accepted":false')),
                                ("x",line.replace('true','1')),("x",line.replace('true','true,"resouces":{}'))):
                path.write_text(ids)
                with self.assertRaises(ValueError):
                    aggregate(io.StringIO(source),contract="x",system="y",limits={},manifest=path)


if __name__ == "__main__":
    unittest.main()
