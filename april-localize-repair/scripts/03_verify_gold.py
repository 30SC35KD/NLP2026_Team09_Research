#!/usr/bin/env python3
"""Phase 0 / P0-E: Lean smoke test of correct / incorrect / replayed proofs.

For a stratified sample of APRIL records this checks, with the real Lean 4
kernel (v4.22.0-rc4 + Mathlib):

  1. ``correct_proof``       elaborates            (the gold is actually valid)
  2. ``incorrect_proof``     fails, and on which line
  3. ``apply_patch(incorrect, gold_hunks)`` behaves the same as ``correct_proof``

Point 2 also produces the decisive test of the label question raised in
``label_reliability.md``: the *actual* compiler line is compared against the
dataset's ``line`` field.

Records are only eligible when the proof is self-contained (carries its own
``import`` statements); APRIL contains many fragments that rely on an ambient
file environment, and this is reported rather than hidden.

Outputs
-------
results/pilot/lean_smoke.md
results/pilot/lean_smoke.json
results/pilot/lean_smoke_raw.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from align import extract_hunks, replay_patch  # noqa: E402
from schema import load_jsonl, normalize_record  # noqa: E402
from verifier import DEFAULT_PROJECT, environment_ready, find_cheating, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
PILOT = ROOT / "results" / "pilot"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]

DEFAULT_IMPORTS = "import Mathlib\n\n"


def save_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def has_imports(src: str) -> bool:
    return any(l.startswith("import ") for l in src.splitlines())


def first_error_lines(dataset_line: int | None, lean_lines: list[int]) -> dict:
    return {
        "dataset_line": dataset_line,
        "lean_error_lines": lean_lines,
        "lean_first_error_line": lean_lines[0] if lean_lines else None,
        "dataset_matches_lean": (
            dataset_line is not None and dataset_line in lean_lines if lean_lines else None
        ),
        "lean_error_after_edit": None,  # filled by caller
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-type", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--max-lines", type=int, default=60)
    ap.add_argument("--splits", nargs="*", default=["val", "test"])
    ap.add_argument("--force", action="store_true", help="run even if ENV_OK is absent")
    ap.add_argument("--inject-imports", action="store_true",
                    help="prepend 'import Mathlib' to fragments lacking imports")
    args = ap.parse_args()

    ok, why = environment_ready()
    print(f"environment_ready={ok} ({why})")
    if not ok and not args.force:
        print("refusing to run the smoke test: the Lean project is not usable yet.")
        print("report this as an unresolved P0-E risk instead of a pass.")
        return 2

    raw_index: dict[str, tuple[str, str, dict]] = {}
    for split in args.splits:
        for t in ERROR_TYPES:
            p = RAW / split / f"{t}_{split}.jsonl"
            if not p.exists():
                continue
            for line in p.open(encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                sid = hashlib.sha256(
                    f"{r['incorrect_proof']}\x00{t}".encode()
                ).hexdigest()
                raw_index[sid] = (split, t, r)

    rows: list[dict] = []
    for split in args.splits:
        p = PROC / f"{split}.jsonl"
        if p.exists():
            rows += load_jsonl(p)

    raw_path = PILOT / "lean_smoke_raw.jsonl"
    raw_path.unlink(missing_ok=True)

    chosen: list[tuple[dict, str, str, dict]] = []
    per_type_count: Counter = Counter()
    # deterministic, spread across error types, prefer short self-contained proofs
    rows.sort(key=lambda r: (r["n_lines_incorrect"], r["sample_id"]))
    for r in rows:
        if per_type_count[r["error_type"]] >= args.per_type:
            continue
        if r["n_lines_incorrect"] > args.max_lines or r["n_hunks"] == 0:
            continue
        hit = raw_index.get(r["sample_id"])
        if not hit:
            continue
        if not has_imports(hit[2]["incorrect_proof"]) and not args.inject_imports:
            continue
        per_type_count[r["error_type"]] += 1
        chosen.append((r, *hit))

    print(f"selected {len(chosen)} records: {dict(per_type_count)}")
    results = []
    for i, (proc, split, et, raw) in enumerate(chosen, 1):
        inc = raw["incorrect_proof"]
        cor = raw["correct_proof"]
        extra = DEFAULT_IMPORTS if (args.inject_imports and not has_imports(inc)) else None
        print(f"\n[{i}/{len(chosen)}] {split}/{et} lines={proc['n_lines_incorrect']} "
              f"dataset_line={proc['error_line_1based']}")

        r_correct = verify_source(cor, timeout=args.timeout, extra_imports=extra)
        r_incorrect = verify_source(inc, timeout=args.timeout, extra_imports=extra)
        hunks = extract_hunks(inc, cor)
        replayed = replay_patch(inc, hunks)
        r_replay = verify_source(replayed, timeout=args.timeout, extra_imports=extra)

        entry = {
            "sample_id": proc["sample_id"],
            "split": split,
            "error_type": et,
            "n_lines": proc["n_lines_incorrect"],
            "dataset_line": proc["error_line_1based"],
            "span": [proc["span_start"], proc["span_end"]],
            "injected_imports": bool(extra),
            "correct": r_correct.to_json(),
            "incorrect": r_incorrect.to_json(),
            "replay": r_replay.to_json(),
            "replay_identical_to_correct_text": replayed == cor,
            "cheating_tokens_in_gold": find_cheating(cor),
            "diagnostic_comparison": {
                "dataset_line": proc["error_line_1based"],
                "lean_error_lines_on_incorrect": r_incorrect.error_lines,
                "dataset_line_reproduced": (
                    proc["error_line_1based"] in r_incorrect.error_lines
                    if proc["error_line_1based"] is not None else None
                ),
            },
        }
        results.append(entry)
        save_jsonl(raw_path, entry)
        print(f"   correct: ok={r_correct.ok} ({r_correct.wall_seconds:.1f}s)   "
              f"incorrect: ok={r_incorrect.ok} errors@{r_incorrect.error_lines[:3]} "
              f"({r_incorrect.wall_seconds:.1f}s)   replay: ok={r_replay.ok} "
              f"({r_replay.wall_seconds:.1f}s)")
        if r_incorrect.timed_out or r_correct.timed_out:
            print("   WARN timeout")

    # ---- summary ----
    n = len(results)
    c_ok = sum(1 for r in results if r["correct"]["ok"])
    i_fail = sum(1 for r in results if not r["incorrect"]["ok"] and not r["incorrect"]["timed_out"])
    rep_ok = sum(1 for r in results if r["replay"]["ok"])
    line_match = [r for r in results if r["diagnostic_comparison"]["dataset_line_reproduced"] is not None]
    n_match = sum(1 for r in line_match if r["diagnostic_comparison"]["dataset_line_reproduced"])
    to = sum(1 for r in results if r["correct"]["timed_out"] or r["incorrect"]["timed_out"] or r["replay"]["timed_out"])

    md = ["# P0-E: Lean smoke test\n"]
    md.append(f"- Lean project: `{DEFAULT_PROJECT}` (Lean 4.22.0-rc4 + Mathlib)")
    md.append(f"- records attempted: {n} (per error type: {dict(per_type_count)})")
    md.append(f"- `correct_proof` elaborates: {c_ok}/{n}")
    md.append(f"- `incorrect_proof` fails as expected: {i_fail}/{n}")
    md.append(f"- replayed gold patch elaborates (== correct): {rep_ok}/{n}")
    md.append(f"- timeouts: {to}")
    md.append(
        f"- dataset `line` reproduced by the live compiler: {n_match}/{len(line_match)}"
    )
    md.append(
        "\n| split | type | lines | dataset line | lean error lines (incorrect) | correct ok | incorrect ok | replay ok |"
    )
    md.append("|---|---|---:|---:|---|---|---|---|")
    for r in results:
        md.append(
            f"| {r['split']} | {r['error_type']} | {r['n_lines']} | {r['dataset_line']} | "
            f"{r['incorrect']['error_lines'][:4]} | {r['correct']['ok']} | "
            f"{r['incorrect']['ok']} | {r['replay']['ok']} |"
        )
    md.append(
        "\n**Reading.** A `correct_proof` that does not elaborate means the gold is not "
        "a standalone unit in this environment; an `incorrect_proof` that elaborates "
        "means the recorded error does not reproduce. Both are environment/protocol "
        "findings, not model findings.\n"
    )
    (PILOT / "lean_smoke.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (PILOT / "lean_smoke.json").write_text(
        json.dumps(
            {
                "project": str(DEFAULT_PROJECT),
                "n": n,
                "correct_ok": c_ok,
                "incorrect_failed": i_fail,
                "replay_ok": rep_ok,
                "timeouts": to,
                "dataset_line_reproduced": f"{n_match}/{len(line_match)}",
                "per_type": dict(per_type_count),
                "results": results,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nwrote {PILOT/'lean_smoke.md'} and lean_smoke.json")
    print(f"correct_ok={c_ok}/{n} incorrect_failed={i_fail}/{n} replay_ok={rep_ok}/{n} "
          f"dataset_line_reproduced={n_match}/{len(line_match)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
