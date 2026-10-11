#!/usr/bin/env python3
"""Phase 0 / G0: audit the raw APRIL JSONL files.

Reads every raw JSONL *independently* (the merged schema is broken on the Hub),
reports per-category counts, field completeness, hash-based split overlap and
within-split group collisions.

Outputs
-------
data/manifests/dataset_audit.json
data/manifests/split_overlap.csv
data/manifests/field_completeness.csv
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from schema import iter_raw, normalize_record  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANI = ROOT / "data" / "manifests"

FIELDS_OF_INTEREST = [
    "incorrect_proof",
    "correct_proof",
    "error",
    "line",
    "col",
    "line_at_error",
    "state_at_error",
    "error_type",
    "src_hash",
    "source",
    "split",
    "explanation",
    "fix_suggestion",
    "theorem",
    "correct_name",
    "incorrect_name",
    "correct_formal",
    "incorrect_formal",
]


def main() -> int:
    files = sorted(RAW.glob("*/*.jsonl"))
    if not files:
        print("no raw jsonl files found under data/raw; run scripts/download_raw.py first")
        return 1

    audit: dict = {"files": {}, "totals": {}, "notes": []}
    overlap_rows: list[dict] = []
    completeness_rows: list[dict] = []

    # key -> {split: count} for leakage checks
    by_src_hash: dict[str, Counter] = defaultdict(Counter)
    by_group: dict[str, Counter] = defaultdict(Counter)
    by_theorem_name: dict[str, Counter] = defaultdict(Counter)
    group_split: dict[str, set[str]] = defaultdict(set)
    group_types: dict[str, Counter] = defaultdict(Counter)

    total_all = 0
    for path in files:
        label = str(path.relative_to(RAW))
        n = 0
        json_errors = 0
        field_present: Counter = Counter()
        field_null: Counter = Counter()
        error_type_counter: Counter = Counter()
        split_counter: Counter = Counter()
        source_counter: Counter = Counter()
        line_missing = 0
        state_missing = 0
        replay_fail = 0
        normalize_skipped = 0

        for raw in iter_raw(path):
            if "__json_error__" in raw:
                json_errors += 1
                continue
            n += 1
            total_all += 1
            for f in FIELDS_OF_INTEREST:
                if f in raw:
                    field_present[f] += 1
                    if raw[f] is None or raw[f] == "":
                        field_null[f] += 1

            sample = normalize_record(raw, label)
            if sample is None:
                normalize_skipped += 1
                continue
            error_type_counter[sample.error_type] += 1
            split_counter[sample.split] += 1
            source_counter[str(sample.source)] += 1
            if sample.error_line_1based is None:
                line_missing += 1
            if not sample.extra.get("has_state_at_error"):
                state_missing += 1
            if not sample.patch_replay_exact:
                replay_fail += 1

            if sample.src_hash:
                by_src_hash[sample.src_hash][sample.split] += 1
            by_group[sample.group_id][sample.split] += 1
            group_split[sample.group_id].add(sample.split)
            group_types[sample.group_id][sample.error_type] += 1
            if sample.theorem:
                by_theorem_name[sample.theorem][sample.split] += 1

        audit["files"][label] = {
            "n_records": n,
            "json_parse_errors": json_errors,
            "normalize_skipped": normalize_skipped,
            "error_type_counts": dict(error_type_counter),
            "split_field_counts": dict(split_counter),
            "source_counts": dict(source_counter.most_common(20)),
            "line_missing": line_missing,
            "state_at_error_missing": state_missing,
            "patch_replay_failures": replay_fail,
            "field_present": dict(field_present),
            "field_null": dict(field_null),
        }
        for f in FIELDS_OF_INTEREST:
            completeness_rows.append(
                {
                    "file": label,
                    "field": f,
                    "present": field_present.get(f, 0),
                    "null_or_empty": field_null.get(f, 0),
                    "n_records": n,
                    "present_rate": round(field_present.get(f, 0) / n, 6) if n else None,
                }
            )
        print(
            f"{label:28s} n={n:7d} json_err={json_errors} "
            f"types={dict(error_type_counter)} line_missing={line_missing} "
            f"replay_fail={replay_fail}"
        )

    audit["totals"] = {
        "n_records": total_all,
        "n_files": len(files),
        "per_split": dict(Counter(k.split("/")[0] for k in audit["files"])),
    }
    audit["totals"]["records_per_split"] = {}
    for label, info in audit["files"].items():
        split = label.split("/")[0]
        audit["totals"]["records_per_split"][split] = (
            audit["totals"]["records_per_split"].get(split, 0) + info["n_records"]
        )

    # ---- leakage / overlap detection -------------------------------------
    def _overlap(store: dict[str, Counter], key_name: str) -> list[dict]:
        rows = []
        for k, counter in store.items():
            splits = {s for s, c in counter.items() if c > 0}
            if len(splits) > 1:
                rows.append(
                    {
                        "key_type": key_name,
                        "key": k,
                        "splits": "|".join(sorted(splits)),
                        "counts": json.dumps(dict(counter)),
                        "total": sum(counter.values()),
                    }
                )
        return rows

    overlap_rows += _overlap(by_src_hash, "src_hash")
    overlap_rows += _overlap(by_group, "sha256(correct_proof)")
    overlap_rows += _overlap(by_theorem_name, "theorem")

    audit["leakage"] = {
        "n_unique_src_hash": len(by_src_hash),
        "n_unique_group_id": len(by_group),
        "n_unique_theorem": len(by_theorem_name),
        "cross_split_src_hash": sum(1 for r in overlap_rows if r["key_type"] == "src_hash"),
        "cross_split_group_id": sum(
            1 for r in overlap_rows if r["key_type"] == "sha256(correct_proof)"
        ),
        "cross_split_theorem": sum(1 for r in overlap_rows if r["key_type"] == "theorem"),
        "within_split_group_collisions": sum(
            1 for g, c in by_group.items() if sum(c.values()) > 1
        ),
        "groups_touching_multiple_error_types": sum(
            1 for g, c in group_types.items() if len(c) > 1
        ),
    }
    MANI.mkdir(parents=True, exist_ok=True)
    (MANI / "dataset_audit.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    with (MANI / "split_overlap.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f, fieldnames=["key_type", "key", "splits", "counts", "total"]
        )
        w.writeheader()
        w.writerows(overlap_rows)

    with (MANI / "field_completeness.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["file", "field", "present", "null_or_empty", "n_records", "present_rate"],
        )
        w.writeheader()
        w.writerows(completeness_rows)

    print("\n=== leakage summary ===")
    for k, v in audit["leakage"].items():
        print(f"  {k}: {v}")
    print(f"\nwrote {MANI/'dataset_audit.json'}")
    print(f"wrote {MANI/'split_overlap.csv'} ({len(overlap_rows)} rows)")
    print(f"wrote {MANI/'field_completeness.csv'} ({len(completeness_rows)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
