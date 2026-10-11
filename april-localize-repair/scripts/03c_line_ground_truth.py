#!/usr/bin/env python3
"""P0-E (decisive): does the live compiler agree with the dataset's `line` field?

This is the experiment that settles the label question raised in
``label_reliability.md``.  For each selected record we now have three line
numbers:

  ``dataset_line``  the shipped annotation,
  ``lean_line``     where Lean 4.22.0-rc4 actually reports the error,
  ``mutation_line`` where the reference repair actually has to happen.

If ``lean_line == dataset_line`` then the shipped annotation faithfully records
what the compiler said, and any gap between ``lean_line`` and
``mutation_line`` is *real compiler behaviour* -- the compiler pointing away
from the fault.  If instead ``lean_line == mutation_line``, the shipped ``line``
is merely offset and the "compiler points away" story collapses.

Records are chosen deliberately: self-contained proofs that are long enough for
the mutation to sit at least 2 lines into the file, so the distinction is
actually observable (the default smoke sample was all 2-line proofs, where the
two hypotheses coincide).

Outputs
-------
results/pilot/line_ground_truth.md / .json / _raw.jsonl
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from align import extract_hunks  # noqa: E402
from verifier import environment_ready, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PILOT = ROOT / "results" / "pilot"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]
IMPORTS = "import Mathlib\n\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-type", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--min-lines", type=int, default=8)
    ap.add_argument("--min-mutation-line", type=int, default=3)
    ap.add_argument("--seed", type=int, default=20261009)
    ap.add_argument("--include-fragments", action="store_true")
    args = ap.parse_args()

    ready, why = environment_ready()
    print(f"environment_ready={ready} ({why})")
    if not ready:
        return 2

    # ---- build candidate pool -------------------------------------------------
    pool: list[tuple[str, str, dict, list[int]]] = []
    for split in ("val", "test"):
        for t in ERROR_TYPES:
            p = RAW / split / f"{t}_{split}.jsonl"
            if not p.exists():
                continue
            for line in p.open(encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                inc = r["incorrect_proof"]
                n = len(inc.splitlines())
                if n < args.min_lines:
                    continue
                if not args.include_fragments and not any(
                    l.startswith("import ") for l in inc.splitlines()
                ):
                    continue
                hunks = extract_hunks(inc, r["correct_proof"])
                if not hunks:
                    continue
                mut0 = min(h.start for h in hunks)
                if mut0 + 1 < args.min_mutation_line:
                    continue
                pool.append((split, t, r, [mut0]))

    print(f"candidate pool: {len(pool)}")

    # stratified choice: for each type take records whose dataset line differs
    # from the mutation line (the interesting "offset" cases) plus a control set
    # where they agree.
    rng = random.Random(args.seed)
    chosen: list[tuple[str, str, dict, list[int], str]] = []
    for t in ERROR_TYPES:
        sub = [x for x in pool if x[1] == t]
        diff = [x for x in sub if x[2].get("line") is not None
                and (x[2]["line"] - 1) != x[3][0]]
        same = [x for x in sub if x[2].get("line") is not None
                and (x[2]["line"] - 1) == x[3][0]]
        rng.shuffle(diff)
        rng.shuffle(same)
        take_diff = min(len(diff), max(1, args.per_type - 2))
        take_same = min(len(same), args.per_type - take_diff)
        for x in diff[:take_diff]:
            chosen.append((*x, "offset"))
        for x in same[:take_same]:
            chosen.append((*x, "control"))
    print(f"chosen: {len(chosen)} "
          f"({collections.Counter(c[4] for c in chosen)}) "
          f"by type {collections.Counter(c[1] for c in chosen)}")

    raw_path = PILOT / "line_ground_truth_raw.jsonl"
    raw_path.unlink(missing_ok=True)
    out = []
    for i, (split, t, r, mut, kind) in enumerate(chosen, 1):
        inc = r["incorrect_proof"]
        extra = None if any(l.startswith("import ") for l in inc.splitlines()) else IMPORTS
        vr = verify_source(inc, timeout=args.timeout, extra_imports=extra)
        lean_lines = vr.error_lines
        lean_first = lean_lines[0] if lean_lines else None
        ds = r.get("line")
        entry = {
            "sample_id": hashlib.sha256(f"{inc}\x00{t}".encode()).hexdigest(),
            "split": split,
            "error_type": t,
            "path": r.get("path"),
            "kind": kind,
            "n_lines": len(inc.splitlines()),
            "dataset_line": ds,
            "mutation_line_1based": mut[0] + 1,
            "lean_error_lines": lean_lines,
            "lean_first_error_line": lean_first,
            "lean_matches_dataset": (lean_first == ds) if (lean_first and ds) else None,
            "lean_matches_mutation": (lean_first == mut[0] + 1) if lean_first else None,
            "offset_dataset_minus_mutation": (ds - 1 - mut[0]) if ds is not None else None,
            "error_message": (vr.error_messages[0][:200] if vr.error_messages else ""),
            "ok": vr.ok,
            "timed_out": vr.timed_out,
            "imported": extra is None,
        }
        out.append(entry)
        with raw_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(
            f"[{i}/{len(chosen)}] {split}/{t} {kind:8s} n={entry['n_lines']:3d} "
            f"ds={ds} mut={entry['mutation_line_1based']} "
            f"lean={lean_first} "
            f"match_ds={entry['lean_matches_dataset']} match_mut={entry['lean_matches_mutation']}"
        )

    # ---- verdict --------------------------------------------------------------
    cmp_ds = [e for e in out if e["lean_matches_dataset"] is not None]
    cmp_mut = [e for e in out if e["lean_matches_mutation"] is not None]
    n_ds = sum(1 for e in cmp_ds if e["lean_matches_dataset"])
    n_mut = sum(1 for e in cmp_mut if e["lean_matches_mutation"])
    offset_cases = [e for e in out if e["kind"] == "offset"]
    off_ds = [e for e in offset_cases if e["lean_matches_dataset"] is not None]
    off_ds_hit = sum(1 for e in off_ds if e["lean_matches_dataset"])
    off_mut = [e for e in offset_cases if e["lean_matches_mutation"] is not None]
    off_mut_hit = sum(1 for e in off_mut if e["lean_matches_mutation"])

    md = ["# P0-E 决定性实验：Live Lean 站在哪一边？\n"]
    md.append(
        "对每条记录同时给出三个行号：数据集 `line`、Lean 4.22.0-rc4 实际报错行、"
        "参考修改所在的变异行。这直接判定 `label_reliability.md` 中的假象假说。\n"
    )
    md.append(f"- 样本数：{len(out)}")
    md.append(f"- **Lean 实际报错行 == 数据集 `line`：{n_ds}/{len(cmp_ds)}**")
    md.append(f"- **Lean 实际报错行 == 变异行：{n_mut}/{len(cmp_mut)}**")
    md.append(
        f"\n只看「数据集 line 与变异行不一致」的 offset 组（n={len(offset_cases)}）："
        f"Lean 支持数据集 = **{off_ds_hit}/{len(off_ds)}**，"
        f"Lean 支持变异行 = {off_mut_hit}/{len(off_mut)}"
    )
    md.append(
        "\n| split | type | kind | n_lines | dataset | mutation | lean error | lean==dataset | lean==mutation |"
    )
    md.append("|---|---|---|---:|---:|---:|---:|:--:|:--:|")
    for e in out:
        md.append(
            f"| {e['split']} | {e['error_type']} | {e['kind']} | {e['n_lines']} | "
            f"{e['dataset_line']} | {e['mutation_line_1based']} | "
            f"{e['lean_first_error_line']} | {e['lean_matches_dataset']} | "
            f"{e['lean_matches_mutation']} |"
        )
    if n_ds >= n_mut and len(cmp_ds):
        md.append(
            "\n**判定：数据集 `line` 忠实记录了编译器实际报错位置。** 因此报错行与变异行之间的"
            "差距是 **Lean 的真实行为**，不是标注假象——`label_reliability.md` 中的"
            "「常数偏移假象」结论需要按此实验结果重新表述。"
        )
    else:
        md.append(
            "\n**判定：Lean 更常报在变异行上。** 支持「数据集 `line` 带偏移」的假象假说。"
        )
    (PILOT / "line_ground_truth.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (PILOT / "line_ground_truth.json").write_text(
        json.dumps(
            {
                "n": len(out),
                "lean_matches_dataset": f"{n_ds}/{len(cmp_ds)}",
                "lean_matches_mutation": f"{n_mut}/{len(cmp_mut)}",
                "offset_group": {
                    "n": len(offset_cases),
                    "lean_supports_dataset": f"{off_ds_hit}/{len(off_ds)}",
                    "lean_supports_mutation": f"{off_mut_hit}/{len(off_mut)}",
                },
                "results": out,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nLean==dataset: {n_ds}/{len(cmp_ds)}   Lean==mutation: {n_mut}/{len(cmp_mut)}")
    print(f"offset group: Lean supports dataset {off_ds_hit}/{len(off_ds)}, "
          f"mutation {off_mut_hit}/{len(off_mut)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
