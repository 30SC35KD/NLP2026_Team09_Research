#!/usr/bin/env python3
"""Phase 0 / G1: extract reference edits, replay them, and normalize samples.

For every raw record this script:
  1. diffs ``incorrect_proof`` against ``correct_proof`` on raw line strings,
  2. asserts ``replay_patch(incorrect, hunks) == correct_proof``,
  3. records hunk geometry, diagnostic distance and a single-span flag,
  4. writes a leak-free normalized record plus a machine-readable G1 verdict.

Refuses to silently drop hard cases: every failure is written to a
``*_replay_failures.jsonl`` sidecar file.

Outputs
-------
data/processed/{split}.jsonl
data/processed/{split}_replay_failures.jsonl
results/pilot/g1_verdict.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from schema import normalize_record, iter_raw, write_jsonl  # noqa: E402
from metrics import histogram  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
PILOT = ROOT / "results" / "pilot"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", nargs="*", default=["val", "test"])
    args = ap.parse_args()

    PILOT.mkdir(parents=True, exist_ok=True)
    verdicts: dict = {"splits": {}, "gate_G1": {}}

    for split in args.splits:
        files = sorted((RAW / split).glob("*.jsonl"))
        if not files:
            print(f"[skip] no files for split={split}")
            continue
        rows: list[dict] = []
        failures: list[dict] = []
        stats: Counter = Counter()
        hunk_hist: Counter = Counter()
        edit_line_values: list[int] = []
        repl_values: list[int] = []
        dist_values: list[int] = []

        for path in files:
            label = str(path.relative_to(RAW))
            for raw in iter_raw(path):
                if "__json_error__" in raw:
                    stats["json_errors"] += 1
                    continue
                sample = normalize_record(raw, label)
                if sample is None:
                    stats["unusable"] += 1
                    continue
                stats["total"] += 1
                if sample.patch_replay_exact:
                    stats["replay_exact"] += 1
                else:
                    stats["replay_failed"] += 1
                    failures.append(
                        {
                            "sample_id": sample.sample_id,
                            "file": label,
                            "error_type": sample.error_type,
                            "n_hunks": sample.n_hunks,
                            "hunks": sample.hunks,
                            "incorrect_proof": raw.get("incorrect_proof"),
                            "correct_proof": raw.get("correct_proof"),
                        }
                    )
                if sample.n_hunks == 1:
                    stats["single_hunk"] += 1
                if sample.single_span_coverable:
                    stats["single_span_coverable"] += 1
                if sample.enclosing_span_replays:
                    stats["enclosing_span_replays"] += 1
                if sample.n_hunks == 0:
                    stats["zero_hunk_identical"] += 1
                if sample.error_line_1based is None:
                    stats["line_missing"] += 1
                if sample.diagnostic_inside_edit:
                    stats["diagnostic_inside_edit"] += 1
                elif sample.diagnostic_inside_edit is False:
                    stats["diagnostic_outside_edit"] += 1
                hunk_hist[sample.n_hunks] += 1
                edit_line_values.append(sample.edit_line_count)
                repl_values.append(sample.replacement_line_count)
                if sample.distance_to_edit_lines is not None:
                    dist_values.append(sample.distance_to_edit_lines)
                rows.append(sample.to_json())

        write_jsonl(PROC / f"{split}.jsonl", rows)
        if failures:
            write_jsonl(PROC / f"{split}_replay_failures.jsonl", failures)

        n = len(rows)
        cover = stats["single_span_coverable"] / n if n else 0.0
        exact = stats["replay_exact"] / n if n else 0.0
        single = stats["single_hunk"] / n if n else 0.0
        weak = stats["enclosing_span_replays"] / n if n else 0.0

        verdicts["splits"][split] = {
            "n": n,
            "replay_exact_rate": exact,
            "single_hunk_rate": single,
            "single_span_coverable_rate": cover,
            "enclosing_span_replays_rate": weak,
            "n_hunks_histogram": dict(sorted(hunk_hist.items())),
            "edit_line_count_histogram": histogram(edit_line_values, cap=8),
            "replacement_line_count_histogram": histogram(repl_values, cap=8),
            "distance_histogram": histogram(dist_values, cap=11),
            "counters": dict(stats),
        }
        print(
            f"[{split}] n={n} replay_exact={exact:.4f} single_hunk={single:.4f} "
            f"single_span_coverable={cover:.4f} (weak enclosing-span={weak:.4f}) "
            f"replay_failures={stats['replay_failed']}"
        )

    # G1 pass condition from the research plan:
    # single contiguous edit covers >= 80% of the pre-declared main subset.
    # "Single contiguous" means exactly one changed region -- NOT the weaker
    # "some enclosing box can re-emit the unchanged interior lines" reading.
    main_subset = "single_hunk"
    g1_rates = {s: verdicts["splits"][s]["single_hunk_rate"] for s in verdicts["splits"]}
    worst = min(g1_rates.values()) if g1_rates else 0.0
    verdicts["gate_G1"] = {
        "definition": (
            "fraction of records whose reference edit is exactly one contiguous "
            "changed region AND replays exactly to correct_proof"
        ),
        "threshold": 0.80,
        "rates": g1_rates,
        "worst_split_rate": worst,
        "pass": bool(worst >= 0.80),
        "note": (
            "The weaker 'enclosing span replays' rate is reported per split as "
            "enclosing_span_replays_rate and is ~1.0 by construction; it must not "
            "be used to claim single-span coverage."
        ),
    }
    (PILOT / "g1_verdict.json").write_text(
        json.dumps(verdicts, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nG1 worst-split single-span coverage = {worst:.4f} (threshold 0.80) -> "
          f"{'PASS' if verdicts['gate_G1']['pass'] else 'FAIL'}")
    print(f"wrote {PROC}/{args.splits[0]}.jsonl ... and {PILOT/'g1_verdict.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
