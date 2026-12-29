# Prometheus recording rules

Add [iwu.rules.yml](iwu.rules.yml) to Prometheus `rule_files` after confirming your exporter emits `iwu_job_count_total` and the five `iwu_*` labels used here. Scrape at least twice per five minutes. Set a distinct scrape `job` or `deployment` label for each deployment. Replicas sharing all labels except `instance` are intentionally combined. Other labels, including contract, system, limits ID, namespace, cluster and optional scope metadata, remain distinct.

Query `iwu:lower_per_1000:rate5m` and `iwu:upper_per_1000:rate5m`. The lower estimate counts passes meeting every limit. The upper estimate adds jobs with an unresolved outcome. A known failure or exceeded limit always misses. Rates use five minutes of samples, refreshed each minute. [Prometheus rate](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate) handles counter resets before aggregation and extrapolates at the edges of the window.

An absent numerator contributes zero only when the denominator is positive. An idle group produces no ratio. Monitor `iwu:unusable_series:count5m` for missing or invalid dimensions, overflow and series with fewer than two observations. The rules suppress affected groups sharing `job`, `cluster`, `namespace` and `deployment` while that signal exists. A label omitted on every deployment cannot distinguish them.

Telemetry can miss an initial event before the first scrape, a whole series or an entire target. Monitor scrape health and exporter errors separately. Use reconciled job reports for exact counts. These estimates bound unresolved outcomes among observed rates and carry no statistical confidence guarantee.

## Verify locally

Run the [Prometheus rule tests](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) from this directory.

~~~sh
promtool check rules iwu.rules.yml
promtool test rules iwu.test.yml
~~~

The fixture repeats the Python exporter’s nine cell counts each minute. Nine of 25 jobs qualify and five are unresolved, giving 360 to 560 per 1,000. Other cases cover sparse cells, distinct deployments and identities, a single replica reset, malformed labels, overflow, warmup and traffic stopping. [Test evidence](validation.json) records the checksummed tool version and results.
