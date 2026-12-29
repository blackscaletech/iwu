"""Create an IWU Outcomes report from one terminal JSON object per line."""
import argparse
import json
import sys
import unicodedata
from contextlib import nullcontext
from pathlib import Path

from iwu import Outcomes


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("repeated key")
        result[key] = value
    return result


def _identifier(value):
    if (type(value) is not str or not value or value != value.strip()
            or not unicodedata.is_normalized("NFC", value)
            or any(unicodedata.category(c) in ("Cc", "Cs") for c in value)):
        raise ValueError("invalid episode ID")
    return value


def _manifest(path):
    ids = set()
    with path.open(encoding="utf-8") as source:
        for line in source:
            key = _identifier(line.rstrip("\r\n"))
            if key in ids:
                raise ValueError("duplicate ID in assignment manifest")
            ids.add(key)
    return ids


def aggregate(source, *, contract, system, limits, manifest=None):
    """Reconcile a terminal stream against an optional file of assigned IDs."""
    out = Outcomes(contract, system, limits=limits)
    pending = None if manifest is None else _manifest(manifest)
    seen = set()
    for line_no, line in enumerate(source, 1):
        try:
            row = json.loads(line, object_pairs_hook=_unique)
            if type(row) is not dict or set(row) not in (
                {"episode_id", "accepted"}, {"episode_id", "accepted", "resources"}
            ):
                raise ValueError("expected episode_id, accepted and optional resources")
            key = _identifier(row["episode_id"])
            if key in seen:
                raise ValueError("duplicate terminal job")
            if pending is not None:
                if key not in pending:
                    raise ValueError("unassigned job")
                pending.remove(key)
            seen.add(key)
            out.record(row["accepted"], row.get("resources", {}))
        except ValueError as error:
            raise ValueError(f"line {line_no}, {error}") from error
    # A missing terminal event is unresolved, even if most completions were successful.
    for _ in pending or ():
        out.record(None)
    return out.report(), len(pending or ())


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", nargs="?", default="-", help="path to JSONL or '-' for stdin")
    parser.add_argument("--contract", required=True, help="versioned workload and verifier identifier")
    parser.add_argument("--system", required=True, help="measured system identifier")
    parser.add_argument("--limit", action="append", default=[], metavar="KEY=NUMBER",
                        help="inclusive upper limit, repeatable")
    parser.add_argument("--manifest", type=Path, help="UTF-8 file with one assigned ID per line")
    args = parser.parse_args()
    try:
        limits = _unique(x.split("=", 1) for x in args.limit)
        limits = {key: json.loads(value) for key, value in limits.items()}
        stream = nullcontext(sys.stdin) if args.input == "-" else open(args.input, encoding="utf-8")
        with stream as source:
            report, missing = aggregate(source, contract=args.contract, system=args.system,
                                        limits=limits, manifest=args.manifest)
    except (ValueError, OSError, OverflowError) as error:
        parser.error(str(error))
    if missing:
        print(f"Missing job results counted as unknown: {missing}", file=sys.stderr)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
