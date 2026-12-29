import unittest
from itertools import product

from iwu import paired_bounds


class PairedTests(unittest.TestCase):
    def test_streamed_reversal(self):
        rows = [(0, 1, 0, 0)] * 2 + [(1, 1, 0, 1)] * 2 + [(0, 0, 1, 1)]
        self.assertEqual(paired_bounds(iter(rows), 2), dict(n=5, m=2, lo=-1, hi=3, tight=1, relaxed=1))

    def test_forced_and_unresolved_flags(self):
        self.assertEqual(paired_bounds([(1, None, None, 0)], 0),
                         dict(n=1, m=0, lo=1, hi=1, tight=1, relaxed=1))
        self.assertEqual(paired_bounds([(None, 1, 0, 0)], 1),
                         dict(n=1, m=1, lo=0, hi=1, tight=None, relaxed=1))
        self.assertEqual(paired_bounds([(None,) * 4] * 3, 2),
                         dict(n=3, m=2, lo=-3, hi=3, tight=None, relaxed=None))

    def test_invalid_inputs(self):
        for rows in [[], [None], [[]], [[1, 1, 1]], [[1] * 5], ["0101"]]:
            with self.assertRaises(ValueError):
                paired_bounds(rows, 0)
        for m in [None, 0.5, -1, 2, False, "0"]:
            with self.assertRaises(ValueError):
                paired_bounds([[1] * 4], m)
        for value in [True, False, -1, 2, 0.5, "1", float("nan")]:
            with self.assertRaises(ValueError):
                paired_bounds([[0, 1, value, 1]], 1)

    def test_all_partial_rows_and_two_job_ledgers(self):
        # Independent oracle: enumerate the nine fully observed row types, then
        # all compatible completions and all assignments for every ledger.
        pairs = [(0, 0), (0, 1), (1, 1)]
        full = [c + r for c, r in product(pairs, repeat=2)]
        choices = {}
        for row in product((0, 1, None), repeat=4):
            possible = [r for r in full if all(v is None or v == b for v, b in zip(row, r))]
            if possible:
                choices[row] = possible
            else:
                with self.assertRaises(ValueError):
                    paired_bounds([row], 0)
        self.assertEqual(len(choices), 64)
        checks = 0
        for n in (1, 2):
            for rows in product(choices, repeat=n):
                gains = [set() for _ in range(n + 1)]
                for completed in product(*(choices[row] for row in rows)):
                    for cols in product((0, 1), repeat=n):
                        gain = sum(r[c] - r[c + 2] for r, c in zip(completed, cols))
                        gains[cols.count(0)].add(gain)
                tight = next(iter(gains[n])) if len(gains[n]) == 1 else None
                relaxed = next(iter(gains[0])) if len(gains[0]) == 1 else None
                for m, values in enumerate(gains):
                    self.assertEqual(paired_bounds(rows, m), dict(
                        n=n, m=m, lo=min(values), hi=max(values), tight=tight, relaxed=relaxed,
                    ))
                    checks += 1
        self.assertEqual(checks, 12_416)


if __name__ == "__main__":
    unittest.main()
