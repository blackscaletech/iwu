# Changelog

## 0.3.0-alpha.1 (2026-12-29)

- Count verified jobs within declared resource limits. Report a range when evidence is incomplete.
- Check existing logs, merge disjoint job counts and compare matched systems under two sets of limits.
- Export a counter through an existing OpenTelemetry meter. Prometheus rules are included.

### Existing S20 users

The original imports, `observe`, `measure` and [S20 bit formula](docs/S20.md) remain available. Keep old bit scores and new qualifying job counts separate. A historical total in bits cannot be converted to a count. Recompute from the original job verdicts and resource measurements when available.

This release corrects empirical tick rounding, tightens record validation and fixes JavaScript block resampling. Some records with missing or extra fields, previously rounded values or inconsistent ticks may now fail validation. Retain original evidence with its implementation version. Rebuild affected records from source before issuing new results.

## 0.2.0-alpha.1 (2026-09-18)

Initial S20 reference implementation and validation data.
