# Checking IWU

Run from the repository root with Python 3.11+ and Node.js 22. No package installation is required.

~~~sh
python3 -m unittest discover -s tests
npm test
python3 tools/compare_outcomes.py
python3 tools/check_repository.py
~~~

The suites check verdicts, resource limits, unknown outcomes, assignment lists, merging and meter updates. The Python suite tries every completion of missing evidence for all 7,381 sequences of up to four jobs, using one example per cell. The paired tests enumerate every valid one-job and two-job input with missing flags, every completion and every quota. The [cross-language test](tools/compare_outcomes.py) exchanges reports in both directions. For another language, start with the [shared examples and expected results](validation/outcomes-vectors.json).

The [Prometheus queries](examples/prometheus/README.md) have separate tests for counter resets, incomplete labels and periods without traffic.

These checks establish how the code handles supplied evidence. A valid report still depends on a sound verifier, complete job records and accurate measurements. The ranges describe the recorded jobs. They do not predict future performance.

## Earlier S20 scores

The [S20 compatibility reference](docs/S20.md) describes the original bit score. The following checks reproduce the stored mathematical results and compare aggregate statistics on 100,000 records. Individual floating-point values can differ in the last digits.

~~~sh
python3 tools/validate_math.py --check validation/MATH-RESULTS.json
python3 tools/crosscheck_fixture.py --check validation/CROSS-LANGUAGE-RESULTS.json
node tools/crosscheck.mjs --check validation/CROSS-LANGUAGE-RESULTS.json
~~~

The [historical study](validation/README.md) used a different reference estimator. Its results apply to that study. They provide no validation of the new job counts or evidence of universal economic benefit.
