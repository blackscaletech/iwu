# Validation evidence

[outcomes-vectors.json](outcomes-vectors.json) contains the current input and output examples for the job counter and the paired comparison. Run the [checks](../VALIDATION.md) to verify an implementation.

## Historical S20 evidence

- `VALIDATION-PROTOCOL.md` is the falsification protocol locked before the first S20
  implementation.
- `PROTOCOL-LOCK.json` records its SHA-256 commitment.
- `MATH-RESULTS.json` is reproduced by `tools/validate_math.py`.
- `CROSS-LANGUAGE-RESULTS.json` is reproduced independently by the Python and
  JavaScript crosscheck programs.
- `AUTHOR-RESULTS.json` contains the original broader holdout, sensitivity,
  dependence, and structured-inference results.

The historical analysis used a research implementation. For a control fraction
r it used (128r + 0.5) / 129, including for smaller control pools, without
S20 tick rounding. The published totals describe that run. Compiling the
actual control counts to S20 ticks can change a group's sign. The author
archive holds the underlying episode ledgers. These files alone cannot
reproduce the original workload run.

The dependence simulation used a t interval over block means. The historical
coverage rate does not establish coverage of the percentile bootstrap helpers.
