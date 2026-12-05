"""Compare complete outputs and timings from matching Omokage benchmark directories."""

import argparse
import csv
import gzip
import json
import sys
from pathlib import Path
from statistics import median

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr


def entries(path):
    with gzip.open(path.with_suffix(".json.gz"), "rt", encoding="utf-8") as stream:
        return json.load(stream)


def first_text(report):
    times = [v for v in report["first_text"] if v is not None]
    return round(median(times) * 1000, 3) if times else None


def output_differences(old, new):
    if old == new:
        return
    if isinstance(old, float) and isinstance(new, float):
        gap = abs(old - new)
        yield gap, gap <= 1e-5 + 1e-4 * abs(old)
    elif isinstance(old, dict) and isinstance(new, dict) and old.keys() == new.keys():
        for key in old:
            yield from output_differences(old[key], new[key])
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for x, y in zip(old, new, strict=True):
            yield from output_differences(x, y)
    else:
        yield None, False


def compare(before, after):
    left, right = (json.loads(path.read_text()) for path in (before, after))
    for key in ("model", "revision", "image_sha256", "options", "backend", "actual_device", "dtype", "gpu", "affinity", "packages", "python"):
        if left[key] != right[key]:
            raise ValueError(tr("{name}: different {key}", name=before.stem, key=key))
    a, b = entries(before), entries(after)
    runs = list(zip(a["samples"], b["samples"], strict=True))
    old, new = a["output"], b["output"]
    raw_equal = old.get("raw") == new.get("raw")
    tokens_equal = old.get("token_ids") == new.get("token_ids")
    tags_equal = old["tags"] == new["tags"] and all(x["tags"] == y["tags"] for x, y in runs)
    text_equal = old["model_text"] == new["model_text"] and all(x["text"] == y["text"] for x, y in runs)
    deltas_equal = all(x["deltas"] == y["deltas"] for x, y in runs)
    differences = list(output_differences(old, new))
    for x, y in runs:
        for key in ("text", "tags", "deltas"):
            differences.extend(output_differences(x[key], y[key]))
    return {
        "model": right["model"],
        "device": right["options"]["device"],
        "engine": right["backend"],
        "requested_backend": right["options"]["backend"],
        "dtype": right["dtype"],
        "budget_mib": right["options"]["weight_budget_mb"],
        "cold_before_ms": round(left["cold"] * 1000, 3),
        "cold_after_ms": round(right["cold"] * 1000, 3),
        "warm_before_ms": round(left["median"] * 1000, 3),
        "warm_after_ms": round(right["median"] * 1000, 3),
        "warm_before_samples_ms": json.dumps([round(t * 1000, 3) for t in left["warm"]]),
        "warm_after_samples_ms": json.dumps([round(t * 1000, 3) for t in right["warm"]]),
        "speedup": round(left["median"] / right["median"], 4),
        "raw_before_ms": round(a["samples"][-1]["seconds"] * 1000, 3),
        "raw_after_ms": round(b["samples"][-1]["seconds"] * 1000, 3),
        "first_text_before_ms": first_text(left),
        "first_text_after_ms": first_text(right),
        "weight_transfer_before_mib": left["transferred"] / 2**20 if left["transferred"] is not None else None,
        "weight_transfer_after_mib": right["transferred"] / 2**20 if right["transferred"] is not None else None,
        "text_equal": text_equal,
        "tags_equal": tags_equal,
        "tokens_equal": tokens_equal,
        "deltas_equal": deltas_equal,
        "raw_equal": raw_equal,
        "exact": not differences,
        "max_abs_score_diff": max((gap for gap, _ in differences if gap is not None), default=0.0),
        "within_tolerance": all(close for _, close in differences),
    }


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--require-exact", action="store_true", help=tr("Fail on any difference, including floating-point roundoff."))
    args = parser.parse_args()
    before = {p.name for p in args.before.glob("*.json")}
    after = {p.name for p in args.after.glob("*.json")}
    if not before or before != after:
        parser.error(tr("unmatched measurement files: {files} ({before} before, {after} after)", files=sorted(before ^ after), before=len(before), after=len(after)))
    rows = [compare(args.before / name, args.after / name) for name in sorted(before)]
    with args.csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    matched = sum(row["exact"] for row in rows)
    close = sum(row["within_tolerance"] for row in rows)
    print(tr("{matched}/{total} exact, {close}/{total} within score tolerance", matched=matched, total=len(rows), close=close))
    return (matched if args.require_exact else close) == len(rows)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
