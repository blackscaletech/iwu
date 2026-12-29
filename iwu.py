"""IWU counts verified jobs that meet declared resource limits.

Use Outcomes for one system, merge for disjoint reports, and paired_bounds
for matched comparisons. The original S20 scoring API is preserved below.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import struct
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from threading import Lock
from typing import Any, Iterable, Mapping

OUTCOMES_PROFILE = "iwu.outcomes/1-draft"
MAX_SAFE_INTEGER = (1 << 53) - 1
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}")
_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_CELLS = tuple(f"{v}.{b}" for v in ("pass", "fail", "unknown")
               for b in ("met", "exceeded", "unknown"))
_UNSET = object()


def _values(values, *, limits=False):
    if values is _UNSET:
        return {}
    if type(values) is not dict:
        raise ValueError("limits and resources must be dictionaries")
    clean = {}
    for key, value in values.items():
        if type(key) is not str or not _NAME.fullmatch(key):
            raise ValueError("invalid resource name")
        if value is None and not limits:
            clean[key] = None
        elif type(value) in (int, float) and 0 <= value <= MAX_SAFE_INTEGER and not (limits and value == MAX_SAFE_INTEGER):
            clean[key] = value or 0
        else:
            raise ValueError("invalid limit or resource value")
    return clean


def _identity(contract, system, limits):
    if any(type(x) is not str or not _ID.fullmatch(x) for x in (contract, system)):
        raise ValueError("expected short ASCII contract and system identifiers")
    limits = _values(limits, limits=True)
    wire = "".join(f"{k}={struct.pack('>d', limits[k]).hex()}\n" for k in sorted(limits))
    return dict(profile=OUTCOMES_PROFILE, contract=contract, system=system, limits=limits,
                limits_id=hashlib.sha256(wire.encode("ascii")).hexdigest())


def _report(identity, counts):
    n = sum(counts.values())
    if n > MAX_SAFE_INTEGER:
        raise OverflowError("job count exceeds the interoperable integer range")
    q = counts["pass.met"]
    u = counts["pass.unknown"] + counts["unknown.met"] + counts["unknown.unknown"]
    p = sum(v for k, v in counts.items() if k.startswith("pass."))
    lo = q / n * 1000 if n else None
    hi = (q + u) / n * 1000 if n else None
    return {**identity, "limits": identity["limits"].copy(), "counts": counts.copy(),
            "jobs": n, "passed": p, "qualified": q, "missed": n - q - u, "unknown": u,
            "per_1000": None if u else lo, "lower_per_1000": lo, "upper_per_1000": hi}


class Outcomes:
    """Accumulate terminal jobs under one fixed contract, system and set of limits.

    record() counts each call. De-duplicate upstream. Use report() for a
    cumulative snapshot. Reuse this object for the life of the stream.
    """

    def __init__(self, contract: str, system: str, *, limits=_UNSET, meter=None):
        self._identity = _identity(contract, system, limits)
        self._counts = dict.fromkeys(_CELLS, 0)
        self._jobs = 0
        self._lock = Lock()
        self._counter = None
        self.export_errors = 0
        if meter is not None:
            if not callable(getattr(meter, "create_counter", None)):
                raise TypeError("invalid OpenTelemetry meter")
            self._counter = meter.create_counter(
                "iwu.job.count", unit="{job}",
                description="Terminal jobs by verifier result and resource limits.",
            )
            if not callable(getattr(self._counter, "add", None)):
                raise TypeError("meter must create a counter with add()")

    def record(self, accepted: bool | None, resources=_UNSET) -> str:
        """Count a final outcome. None means unobserved, False means known failure."""
        if accepted is not None and type(accepted) is not bool:
            raise ValueError("expected a boolean verdict or None")
        values = _values(resources)
        verdict = "unknown" if accepted is None else "pass" if accepted else "fail"
        budget = "met"
        for key, cap in self._identity["limits"].items():
            value = values.get(key)
            if value is None:
                budget = "unknown"
            elif value > cap:
                budget = "exceeded"
                break
        with self._lock:
            if self._jobs >= MAX_SAFE_INTEGER:
                raise OverflowError("too many jobs in this stream")
            self._counts[f"{verdict}.{budget}"] += 1
            self._jobs += 1
        if self._counter is not None:
            try:
                self._counter.add(1, {
                    "iwu.contract": self._identity["contract"],
                    "iwu.system": self._identity["system"],
                    "iwu.limits.id": self._identity["limits_id"],
                    "iwu.verdict": verdict,
                    "iwu.budget": budget,
                })
            except Exception:
                # A local job already counted must never be retried on export failure.
                with self._lock:
                    self.export_errors += 1
        if verdict == "fail" or budget == "exceeded":
            return "missed"
        if verdict == "unknown" or budget == "unknown":
            return "unknown"
        return "qualified"

    def report(self) -> dict:
        """Return a detached cumulative snapshot. No observations means no rate."""
        with self._lock:
            return _report(self._identity, self._counts)


def _validate(report):
    if type(report) is not dict:
        raise ValueError("expected a report")
    ident = _identity(report.get("contract"), report.get("system"), report.get("limits"))
    counts = report.get("counts")
    if type(counts) is not dict or counts.keys() != set(_CELLS):
        raise ValueError("expected all nine outcome cells")
    # A parsed JSON number like 1.0 is an integer in the common wire format.
    for name, value in counts.items():
        if (type(value) not in (int, float) or not 0 <= value <= MAX_SAFE_INTEGER or int(value) != value):
            raise ValueError("invalid job count")
        if not ident["limits"] and value and not name.endswith(".met"):
            raise ValueError("an empty budget must be met")
    expected = _report(ident, {k: int(v) for k, v in counts.items()})
    if report.keys() != expected.keys():
        raise ValueError("unexpected report fields")
    for key, value in expected.items():
        actual = report[key]
        if type(value) is float:
            good = (type(actual) in (int, float) and 0 <= actual <= 1000
                    and abs(actual - value) <= 1e-9)
        elif type(value) is int:
            good = type(actual) in (int, float) and actual == value
        else:
            good = type(actual) is type(value) and actual == value
        if not good:
            raise ValueError(f"inconsistent report field {key}")
    return ident


def merge(reports: list[dict]) -> dict:
    """Add validated snapshots from disjoint jobs. Never add overlapping time windows."""
    if type(reports) is not list or not reports:
        raise ValueError("expected a nonempty list of reports")
    total = dict.fromkeys(_CELLS, 0)
    identity = None
    for report in reports:
        current = _validate(report)
        if identity is not None and current != identity:
            raise ValueError("incompatible contract, system or limits")
        identity = current
        for key in _CELLS:
            total[key] += int(report["counts"][key])
    return _report(identity, total)


# Optional comparison of matched jobs at two service levels.

def _extremes(tight, relaxed):
    if tight == 1 and relaxed == 0:
        raise ValueError("tight success must imply relaxed success")
    # Possible completions form a chain 00 <= 01 <= 11. A known tight
    # success forces relaxed success, and a relaxed failure forces tight failure.
    low = 0 if tight is None else tight
    high = 1 if relaxed is None else relaxed
    return (low, low if relaxed is None else relaxed), (high if tight is None else tight, high)


@dataclass
class _Gains:
    tight: int = 0
    relaxed: int = 0
    down: int = 0
    up: int = 0

    def add(self, candidate, reference):
        tight = candidate[0] - reference[0]
        relaxed = candidate[1] - reference[1]
        self.tight += tight
        self.relaxed += relaxed
        # Each system loses 0 or 1 success on tightening, so the change
        # in their difference is -1, 0 or 1.
        self.down += tight < relaxed
        self.up += tight > relaxed

    def minimum(self, n, m):
        # Choose negative changes first, then zeros, then any forced positives.
        return self.relaxed - min(m, self.down) + max(0, m - (n - self.up))


def paired_bounds(rows, m):
    """Bound candidate minus reference successes when exactly m shared jobs are tight.

    Stream (candidate tight, candidate relaxed, reference tight, reference relaxed)
    rows of 0, 1 or None. Both tiers must rescore the same job outcomes. Unknown
    flags may vary freely subject to nesting. Unresolved endpoint totals are None.
    """
    if type(m) not in (int, float) or not 0 <= m < 2**53 or int(m) != m:
        raise ValueError("m must be a nonnegative integer")
    m = int(m)
    forward = _Gains()
    reverse = _Gains()
    n = 0
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 4:
            raise ValueError("expected four outcomes per matched job")
        if any(v is not None and (type(v) not in (int, float) or v not in (0, 1)) for v in row):
            raise ValueError("each outcome must be 0, 1 or None")
        ct, cr, rt, rr = (None if x is None else int(x) for x in row)
        c_min, c_max = _extremes(ct, cr)
        r_min, r_max = _extremes(rt, rr)
        # The same completion minimizes the difference for every assignment.
        # Negating the minimum in the opposite direction gives the maximum.
        forward.add(c_min, r_max)
        reverse.add(r_min, c_max)
        n += 1
    if n == 0 or n >= 2**53 or m > n:
        raise ValueError("expected nonempty rows and m no larger than the job count")
    return {
        "n": n, "m": m,
        "lo": forward.minimum(n, m), "hi": -reverse.minimum(n, m),
        "tight": forward.tight if forward.tight == -reverse.tight else None,
        "relaxed": forward.relaxed if forward.relaxed == -reverse.relaxed else None,
    }


# S20 compatibility. Scores are in bits, separate from job counts.

SPEC_VERSION = "IWU-S20/0.2-draft"
SCALE_BITS = 20
SCALE = 1 << SCALE_BITS
_DERIVED_REL_TOL = 4 * math.ulp(1.0)
_RECORD_FIELDS = frozenset({
    "schema", "episode_id", "system_id", "block_id", "registry_id", "stratum_id",
    "verifier_id", "reference_id", "reference_ticks", "reference_denominator",
    "reference_source", "accepted", "identity_sha256", "reference_probability",
    "difficulty_bits", "iwu", "resources",
})


class IWUError(ValueError):
    """Raised when an IWU-S20 input or record is invalid."""


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise IWUError(f"{label} must be a non-empty string")
    normalized = unicodedata.normalize("NFC", value)
    if normalized != normalized.strip():
        raise IWUError(f"{label} must not have leading or trailing whitespace")
    return normalized


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise IWUError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise IWUError(f"{label} must be finite")
    return result


def _safe_integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < minimum
        or value > MAX_SAFE_INTEGER
    ):
        raise IWUError(
            f"{label} must be an integer in [{minimum},{MAX_SAFE_INTEGER}]"
        )
    return value


def probability_to_ticks(reference_probability: Any) -> int:
    """Quantize an analytical probability to the nearest S20 tick."""

    probability = _number(reference_probability, "reference_probability")
    if not 0.0 < probability < 1.0:
        raise IWUError("reference_probability must be strictly between zero and one")
    ticks = int(math.floor(probability * SCALE + 0.5))
    if not 1 <= ticks < SCALE:
        raise IWUError("reference_probability is outside the representable S20 range")
    return ticks


def resolve_reference(
    *,
    reference_ticks: int | None = None,
    reference_probability: float | None = None,
    reference_successes: int | None = None,
    reference_trials: int | None = None,
) -> dict[str, Any]:
    """Resolve exactly one S20 reference representation.

    Production registries should normally store ``reference_ticks``. Analytical
    probabilities and empirical counts are convenience inputs for registry
    construction and small integrations.
    """

    ticks_mode = reference_ticks is not None
    probability_mode = reference_probability is not None
    counts_mode = reference_successes is not None or reference_trials is not None
    if sum((ticks_mode, probability_mode, counts_mode)) != 1:
        raise IWUError(
            "provide exactly one of reference_ticks, reference_probability, "
            "or the reference_successes/reference_trials pair"
        )

    if ticks_mode:
        ticks = _safe_integer(reference_ticks, "reference_ticks", minimum=1)
        if ticks >= SCALE:
            raise IWUError(f"reference_ticks must be below {SCALE}")
        source = {"method": "s20_ticks"}
    elif probability_mode:
        ticks = probability_to_ticks(reference_probability)
        source = {"method": "analytical"}
    else:
        successes = _safe_integer(
            reference_successes, "reference_successes", minimum=0
        )
        trials = _safe_integer(reference_trials, "reference_trials", minimum=1)
        if successes > trials:
            raise IWUError("reference_successes must not exceed reference_trials")
        # Round the exact KT fraction to nearest tick, breaking ties upward.
        denominator = trials + 1
        ticks = ((2 * successes + 1) * SCALE + denominator) // (2 * denominator)
        if not 1 <= ticks < SCALE:
            raise IWUError("reference_probability is outside the representable S20 range")
        source = {
            "method": "krichevsky_trofimov",
            "successes": successes,
            "trials": trials,
        }

    return {
        "resolution_bits": SCALE_BITS,
        "reference_ticks": ticks,
        "reference_denominator": SCALE,
        "reference_probability": ticks / SCALE,
        "reference_source": source,
    }


def canonical_json(value: Any) -> str:
    """Canonical JSON for the integer/string/boolean core identity object."""

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def score_from_ticks(accepted: bool, reference_ticks: int) -> float:
    """Score one verified outcome against an S20 reference."""

    if not isinstance(accepted, bool):
        raise IWUError("accepted must be boolean")
    ticks = _safe_integer(reference_ticks, "reference_ticks", minimum=1)
    if ticks >= SCALE:
        raise IWUError(f"reference_ticks must be below {SCALE}")
    probability = ticks / SCALE
    difficulty_bits = -math.log2(probability)
    if accepted:
        return difficulty_bits
    return -(probability / (1.0 - probability)) * difficulty_bits


def score_from_probability(accepted: bool, reference_probability: float) -> float:
    """Convenience wrapper that first quantizes the probability to S20."""

    return score_from_ticks(accepted, probability_to_ticks(reference_probability))


def expected_iwu(treatment_probability: float, reference_ticks: int) -> float:
    """Expected IWU at treatment pass probability ``q`` and represented S20 ``p``."""

    treatment = _number(treatment_probability, "treatment_probability")
    if not 0.0 <= treatment <= 1.0:
        raise IWUError("treatment_probability must be in [0,1]")
    ticks = _safe_integer(reference_ticks, "reference_ticks", minimum=1)
    if ticks >= SCALE:
        raise IWUError(f"reference_ticks must be below {SCALE}")
    reference = ticks / SCALE
    return ((treatment - reference) / (1.0 - reference)) * (-math.log2(reference))


def _validated_resources(resources: Mapping[str, Any] | None) -> dict[str, float | None]:
    if resources is None:
        return {}
    if not isinstance(resources, Mapping):
        raise IWUError("resources must be an object")
    output: dict[str, float | None] = {}
    for raw_name, value in resources.items():
        name = _identifier(raw_name, "resource name")
        if name in output:
            raise IWUError(f"duplicate normalized resource name: {name}")
        if value is None:
            output[name] = None
            continue
        amount = _number(value, f"resources.{name}")
        if amount < 0.0:
            raise IWUError(f"resources.{name} must be non-negative")
        output[name] = amount
    return dict(sorted(output.items()))


def _core_identity(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact, cross-language hash surface (no floats)."""

    return {
        "schema": record["schema"],
        "episode_id": record["episode_id"],
        "system_id": record["system_id"],
        "block_id": record["block_id"],
        "registry_id": record["registry_id"],
        "stratum_id": record["stratum_id"],
        "verifier_id": record["verifier_id"],
        "reference_id": record["reference_id"],
        "reference_ticks": record["reference_ticks"],
        "reference_source": record["reference_source"],
        "accepted": record["accepted"],
    }


def observe(
    *,
    episode_id: str,
    system_id: str,
    accepted: bool,
    registry_id: str,
    stratum_id: str,
    verifier_id: str,
    reference_id: str,
    block_id: str,
    reference_ticks: int | None = None,
    reference_probability: float | None = None,
    reference_successes: int | None = None,
    reference_trials: int | None = None,
    resources: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Create one IWU-S20 record after automatic verification."""

    if not isinstance(accepted, bool):
        raise IWUError("accepted must be boolean")
    reference = resolve_reference(
        reference_ticks=reference_ticks,
        reference_probability=reference_probability,
        reference_successes=reference_successes,
        reference_trials=reference_trials,
    )
    record: dict[str, Any] = {
        "schema": SPEC_VERSION,
        "episode_id": _identifier(episode_id, "episode_id"),
        "system_id": _identifier(system_id, "system_id"),
        "block_id": _identifier(block_id, "block_id"),
        "registry_id": _identifier(registry_id, "registry_id"),
        "stratum_id": _identifier(stratum_id, "stratum_id"),
        "verifier_id": _identifier(verifier_id, "verifier_id"),
        "reference_id": _identifier(reference_id, "reference_id"),
        "reference_ticks": reference["reference_ticks"],
        "reference_denominator": SCALE,
        "reference_source": reference["reference_source"],
        "accepted": accepted,
    }
    record["identity_sha256"] = sha256_json(_core_identity(record))
    probability = reference["reference_probability"]
    record["reference_probability"] = probability
    record["difficulty_bits"] = -math.log2(probability)
    record["iwu"] = score_from_ticks(accepted, reference["reference_ticks"])
    record["resources"] = _validated_resources(resources)
    return record


def validate_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a record and return a normalized shallow copy."""

    if not isinstance(record, Mapping):
        raise IWUError("record must be an object")
    if record.get("schema") != SPEC_VERSION:
        raise IWUError(f"schema must equal {SPEC_VERSION}")

    output = dict(record)
    if output.keys() != _RECORD_FIELDS:
        raise IWUError("record must contain exactly the IWU-S20 fields")
    if not isinstance(output["resources"], Mapping):
        raise IWUError("resources must be an object")
    for field in (
        "episode_id",
        "system_id",
        "block_id",
        "registry_id",
        "stratum_id",
        "verifier_id",
        "reference_id",
    ):
        normalized = _identifier(output.get(field), field)
        if normalized != output[field]:
            raise IWUError(f"{field} must use NFC normalization")

    ticks = _safe_integer(output.get("reference_ticks"), "reference_ticks", minimum=1)
    if ticks >= SCALE or output.get("reference_denominator") != SCALE:
        raise IWUError("record is not an S20 probability representation")
    if not isinstance(output.get("accepted"), bool):
        raise IWUError("accepted must be boolean")

    source = output.get("reference_source")
    if not isinstance(source, Mapping):
        raise IWUError("reference_source must be an object")
    method = source.get("method")
    if method == "krichevsky_trofimov":
        if set(source) != {"method", "successes", "trials"}:
            raise IWUError("unsupported or malformed reference_source")
        resolved = resolve_reference(
            reference_successes=source.get("successes"),
            reference_trials=source.get("trials"),
        )
        if resolved["reference_ticks"] != ticks:
            raise IWUError("reference_source counts do not produce reference_ticks")
    elif method not in {"analytical", "s20_ticks"} or set(source) != {"method"}:
        raise IWUError("unsupported or malformed reference_source")

    probability = ticks / SCALE
    observed_probability = _number(output.get("reference_probability"), "reference_probability")
    if observed_probability != probability:
        raise IWUError("reference_probability does not match reference_ticks")
    difficulty = -math.log2(probability)
    observed_difficulty = _number(output["difficulty_bits"], "difficulty_bits")
    if abs(observed_difficulty - difficulty) > _DERIVED_REL_TOL * difficulty:
        raise IWUError("difficulty_bits does not match reference_ticks")
    expected_score = score_from_ticks(output["accepted"], ticks)
    observed_score = _number(output["iwu"], "iwu")
    if abs(observed_score - expected_score) > _DERIVED_REL_TOL * abs(expected_score):
        raise IWUError("iwu does not match the IWU-S20 formula")
    expected_hash = sha256_json(_core_identity(output))
    if output.get("identity_sha256") != expected_hash:
        raise IWUError("identity_sha256 does not match the core record")
    # Allow small cross-runtime log2 differences but sum only local recomputations.
    output["difficulty_bits"] = difficulty
    output["iwu"] = expected_score
    output["resources"] = _validated_resources(output["resources"])
    return output


def measure(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate comparable IWU-S20 records and resource telemetry."""

    if isinstance(records, (str, bytes, Mapping)):
        raise IWUError("records must be an iterable of objects")
    rows = [validate_record(record) for record in records]
    if not rows:
        raise IWUError("at least one record is required")

    seen: set[str] = set()
    for row in rows:
        episode_id = row["episode_id"]
        if episode_id in seen:
            raise IWUError(f"duplicate episode_id: {episode_id}")
        seen.add(episode_id)

    comparable_fields = (
        "schema",
        "system_id",
        "registry_id",
        "verifier_id",
        "reference_id",
    )
    for field in comparable_fields:
        if len({row[field] for row in rows}) != 1:
            raise IWUError(f"mixed {field} values must not be merged")

    total = math.fsum(row["iwu"] for row in rows)
    resource_names = sorted({name for row in rows for name in row["resources"]})
    resource_totals: dict[str, float | None] = {}
    iwu_per_resource: dict[str, float | None] = {}
    for name in resource_names:
        values = [row["resources"].get(name) for row in rows]
        if any(value is None for value in values):
            resource_totals[name] = None
            iwu_per_resource[name] = None
            continue
        amount = math.fsum(float(value) for value in values)
        resource_totals[name] = amount
        iwu_per_resource[name] = total / amount if amount > 0.0 else None

    return {
        "schema": SPEC_VERSION,
        "system_id": rows[0]["system_id"],
        "registry_id": rows[0]["registry_id"],
        "verifier_id": rows[0]["verifier_id"],
        "reference_id": rows[0]["reference_id"],
        "episode_count": len(rows),
        "block_count": len({row["block_id"] for row in rows}),
        "stratum_count": len({row["stratum_id"] for row in rows}),
        "accepted_count": sum(row["accepted"] for row in rows),
        "acceptance_rate": sum(row["accepted"] for row in rows) / len(rows),
        "iwu_total": total,
        "iwu_per_episode": total / len(rows),
        "resource_totals": resource_totals,
        "iwu_per_resource": iwu_per_resource,
    }


def block_bootstrap_interval(
    records: Iterable[Mapping[str, Any]],
    *,
    iterations: int = 2_000,
    confidence: float = 0.95,
    seed: int = 0,
) -> dict[str, Any]:
    """Fixed-reference interval from resampling declared independent blocks.

    This interval does not include uncertainty in estimated reference
    probabilities. Public inferential claims must handle that uncertainty from
    the underlying reference observations as well.
    """

    rows = [validate_record(record) for record in records]
    measure(rows)
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 100:
        raise IWUError("iterations must be an integer of at least 100")
    confidence_value = _number(confidence, "confidence")
    if not 0.0 < confidence_value < 1.0:
        raise IWUError("confidence must be strictly between zero and one")

    blocks: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        blocks[row["block_id"]].append(row["iwu"])
    if len(blocks) < 2:
        raise IWUError("at least two declared independent blocks are required")

    values = list(blocks.values())
    rng = random.Random(seed)
    estimates: list[float] = []
    for _ in range(iterations):
        sampled = [values[rng.randrange(len(values))] for _ in values]
        count = sum(len(block) for block in sampled)
        estimates.append(math.fsum(value for block in sampled for value in block) / count)
    estimates.sort()
    alpha = (1.0 - confidence_value) / 2.0

    def quantile(probability: float) -> float:
        position = probability * (len(estimates) - 1)
        lower = math.floor(position)
        upper = math.ceil(position)
        if lower == upper:
            return estimates[lower]
        fraction = position - lower
        return estimates[lower] * (1.0 - fraction) + estimates[upper] * fraction

    return {
        "scope": "fixed_reference_candidate_blocks_only",
        "confidence": confidence_value,
        "iterations": iterations,
        "block_count": len(blocks),
        "point_iwu_per_episode": math.fsum(row["iwu"] for row in rows) / len(rows),
        "lower_iwu_per_episode": quantile(alpha),
        "upper_iwu_per_episode": quantile(1.0 - alpha),
        "reference_estimation_uncertainty_included": False,
    }
