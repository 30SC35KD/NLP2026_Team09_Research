#!/usr/bin/env python3
"""Import recovery for non-self-contained APRIL fragments.

Background
----------
Only 72% of APRIL val/test records carry their own ``import`` statements, and
that 28% is exactly where the *aligned* (d=0) examples live: after requiring
self-containment, the aligned group collapses to 68 records versus 7,209
misaligned.  Without an aligned group the A7/RQ3 ablation cannot be run, so
before declaring the design infeasible we try to make the fragments compilable.

Two stages
----------
``baseline``  prepend a fixed import block (``import Mathlib``) and compile.
``recover``   for the baseline failures, guess a minimal module set by
              (a) reusing the module names that the *compilable* records of the
              same source file import, and (b) resolving the identifiers that
              appear in the Lean error message and the proof body against
              Mathlib's own module index, then pick the smallest set that makes
              the fragment elaborate.

A fragment counts as recovered only when the gold-corrected proof also
compiles, since the point is to make the *repair* measurable, not just to make
some file parse.

Outputs
-------
results/pilot/import_recovery.md / .json / _raw.jsonl
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from align import extract_hunks  # noqa: E402
from verifier import environment_ready, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PILOT = ROOT / "results" / "pilot"
MATHLIB = Path.home() / "april-lean-env" / ".lake" / "packages" / "mathlib" / "Mathlib"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]
BASE_IMPORTS = "import Mathlib\n\n"

# identifiers that carry no Mathlib module information
STOPWORDS = {
    "theorem", "lemma", "example", "by", "have", "exact", "apply", "intro", "simp",
    "rw", "rewrite", "cases", "rcases", "obtain", "refine", "convert", "calc", "all_goals",
    "type", "mismatch", "expected", "failed", "application", "function", "argument",
    "unknown", "identifier", "unsolved", "goals", "tactic", "true", "false", "prop",
    "sorry", "admit", "this", "with", "from", "using", "where", "else", "then",
    "Nat", "Int", "Real", "Complex", "List", "Set", "Prop", "Type", "Sort",
    "inst", "h", "x", "y", "z", "a", "b", "c", "n", "m", "k", "f", "g", "p", "q",
}


def module_index() -> dict[str, list[str]]:
    """Map leaf module name -> [module path], e.g. 'order.basic' -> ['Mathlib.Order.Basic']."""
    idx: dict[str, list[str]] = collections.defaultdict(list)
    if not MATHLIB.is_dir():
        return idx
    for p in MATHLIB.rglob("*.lean"):
        rel = p.relative_to(MATHLIB.parent).with_suffix("")
        parts = rel.parts  # ('Mathlib', 'Order', 'Basic')
        idx[".".join(parts).lower()].append(".".join(parts))
        idx[parts[-1].lower()].append(".".join(parts))
    return idx


def has_import_block(src: str) -> bool:
    return any(l.startswith("import ") for l in src.split("\n\n", 1)[0].splitlines())


def identifiers_in(text: str) -> list[str]:
    """Dotted Lean identifiers, longest first, deduplicated."""
    found = re.findall(r"[A-Za-z_][A-Za-z0-9_'.]*(?:\.[A-Za-z_][A-Za-z0-9_']*)*", text or "")
    seen: dict[str, None] = {}
    for f in found:
        f = f.strip(".")
        if len(f) < 3 or f in STOPWORDS:
            continue
        seen.setdefault(f, None)
    return sorted(seen, key=len, reverse=True)


def candidate_modules(text: str, idx: dict[str, list[str]], limit: int) -> list[str]:
    """Map identifiers appearing in `text` to candidate Mathlib modules."""
    out: list[str] = []
    seen = set()
    for ident in identifiers_in(text):
        # try progressively shorter prefixes: A.B.C -> a.b.c, b.c, c
        parts = ident.split(".")
        for i in range(len(parts)):
            key = ".".join(parts[i:]).lower()
            for mod in idx.get(key, []):
                if mod not in seen:
                    seen.add(mod)
                    out.append(mod)
                    if len(out) >= limit:
                        return out
        if len(out) >= limit:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="val")
    ap.add_argument("--sample", type=int, default=120, help="records to try")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--cand-limit", type=int, default=25)
    ap.add_argument("--seed", type=int, default=20261009)
    ap.add_argument("--stage", choices=["baseline", "recover", "both"], default="both")
    args = ap.parse_args()

    ready, why = environment_ready()
    print(f"environment_ready={ready} ({why})")
    if not ready:
        return 2

    # ---- gather fragments, weighted so all four types are represented -------
    frags: list[dict] = []
    for t in ERROR_TYPES:
        p = RAW / args.split / f"{t}_{args.split}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if has_import_block(r["incorrect_proof"]):
                continue
            r["_type"] = t
            frags.append(r)
    print(f"non-self-contained {args.split} records: {len(frags)}")

    # reuse imports from self-contained records of the same source file
    by_hash_imports: dict[str, set[str]] = collections.defaultdict(set)
    for t in ERROR_TYPES:
        p = RAW / args.split / f"{t}_{args.split}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            head = r["incorrect_proof"].split("\n\n", 1)[0]
            imps = {l.strip() for l in head.splitlines() if l.startswith("import ")}
            if imps:
                by_hash_imports[str(r.get("src_hash"))].update(imps)

    rng = random.Random(args.seed)
    per_type = collections.defaultdict(list)
    for r in frags:
        per_type[r["_type"]].append(r)
    chosen: list[dict] = []
    for t in ERROR_TYPES:
        pool = per_type[t]
        rng.shuffle(pool)
        chosen += pool[: max(1, args.sample // len(ERROR_TYPES))]
    print(f"sampled {len(chosen)} fragments for recovery: "
          f"{collections.Counter(r['_type'] for r in chosen)}")

    idx = module_index() if args.stage in ("recover", "both") else {}
    print(f"mathlib module index entries: {len(idx)}")

    raw_path = PILOT / "import_recovery_raw.jsonl"
    raw_path.unlink(missing_ok=True)
    results = []

    for i, r in enumerate(chosen, 1):
        inc = r["incorrect_proof"]
        cor = r["correct_proof"]
        rec = {
            "sample_id": hashlib.sha256(f"{inc}\x00{r['_type']}".encode()).hexdigest(),
            "error_type": r["_type"],
            "src_hash": str(r.get("src_hash")),
            "dataset_line": r.get("line"),
            "n_lines": len(inc.splitlines()),
        }

        # --- stage 1: baseline `import Mathlib` ---------------------------
        v = verify_source(inc, timeout=args.timeout, extra_imports=BASE_IMPORTS)
        rec["baseline_ok"] = v.ok
        rec["baseline_seconds"] = round(v.wall_seconds, 1)
        rec["baseline_error"] = (v.error_messages[0][:150] if v.error_messages else "")

        if v.ok:
            # incorrect compiling is not enough: the gold must also compile
            vc = verify_source(cor, timeout=args.timeout, extra_imports=BASE_IMPORTS)
            rec["gold_ok"] = vc.ok
            rec["method"] = "import Mathlib"
            rec["recovered"] = vc.ok
            if not vc.ok:
                rec["gold_error"] = vc.error_messages[0][:150] if vc.error_messages else ""
            results.append(rec)
            with raw_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{i}/{len(chosen)}] {r['_type']:5s} baseline_ok={v.ok} gold_ok={rec['gold_ok']}")
            continue

        rec["gold_ok"] = None
        rec["method"] = None
        rec["recovered"] = False

        if args.stage == "baseline":
            results.append(rec)
            with raw_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{i}/{len(chosen)}] {r['_type']:5s} baseline_ok=False (stage=baseline)")
            continue

        # --- stage 2: recover a module set --------------------------------
        seeds: list[str] = []
        # (a) imports used by compilable siblings of the same source file
        for imp in sorted(by_hash_imports.get(rec["src_hash"], set())):
            mod = imp.replace("import ", "").strip()
            if mod and mod != "Mathlib":
                seeds.append(mod)
        # (b) modules inferred from the error text + proof body
        text = (r.get("error") or "") + "\n" + inc
        seeds += candidate_modules(text, idx, args.cand_limit)

        tried: list[str] = []
        chosen_mods: list[str] = []
        for mod in seeds:
            if mod in tried:
                continue
            tried.append(mod)
            imps = "".join(f"import {m}\n" for m in chosen_mods + [mod]) + "\n"
            v2 = verify_source(inc, timeout=args.timeout, extra_imports=imps)
            if v2.ok:
                chosen_mods.append(mod)
                break
        rec["tried_modules"] = tried[:12]
        rec["recovered_modules"] = chosen_mods
        rec["n_tried"] = len(tried)

        if chosen_mods:
            imps = "".join(f"import {m}\n" for m in chosen_mods) + "\n"
            vc = verify_source(cor, timeout=args.timeout, extra_imports=imps)
            rec["gold_ok"] = vc.ok
            rec["recovered"] = vc.ok
            rec["method"] = "+".join(chosen_mods)
            if not vc.ok:
                rec["gold_error"] = vc.error_messages[0][:150] if vc.error_messages else ""
        results.append(rec)
        with raw_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(
            f"[{i}/{len(chosen)}] {r['_type']:5s} baseline=False "
            f"recovered={rec['recovered']} mods={chosen_mods} tried={len(tried)}"
        )

    # ---- summary -------------------------------------------------------------
    n = len(results)
    base_ok = sum(1 for r in results if r.get("baseline_ok"))
    gold_ok = sum(1 for r in results if r.get("gold_ok"))
    recovered = sum(1 for r in results if r.get("recovered"))
    by_type = collections.defaultdict(lambda: collections.Counter())
    for r in results:
        by_type[r["error_type"]]["n"] += 1
        by_type[r["error_type"]]["baseline_incorrect_ok"] += bool(r.get("baseline_ok"))
        by_type[r["error_type"]]["gold_ok"] += bool(r.get("gold_ok"))

    md = ["# 导入恢复实验：能否救回「对齐组」？\n"]
    md.append(
        "目的：APRIL 中 28% 的记录不自带 `import`，而这批正好是对齐组的所在地"
        "（要求自包含后对齐组只剩 68 条）。本实验测试能否给这些片段补上 import，"
        "使其可被 Lean 验证。\n"
    )
    md.append(f"- split: `{args.split}`，抽样片段数：{n}")
    md.append(f"- **只加 `import Mathlib` 即可编译（incorrect）：{base_ok}/{n}**")
    md.append(f"- 连 gold 修正后也能编译（真正可评测）：{gold_ok}/{n}")
    if args.stage != "baseline":
        md.append(f"- 经模块恢复后额外救回：{recovered - base_ok if recovered > base_ok else 0}")
    md.append("\n| type | n | +import Mathlib 可编译 | gold 也可编译 |")
    md.append("|---|---:|---:|---:|")
    for t in ERROR_TYPES:
        c = by_type.get(t)
        if c:
            md.append(
                f"| {t} | {c['n']} | {c['baseline_incorrect_ok']} | {c['gold_ok']} |"
            )
    md.append(
        "\n**判读**：`import Mathlib` 对片段的有效率决定这条路是否值得走。"
        "若 gold 可编译率接近 `import Mathlib` 可编译率，说明片段缺的只是导入上下文；"
        "若差距大，说明片段依赖原文件的 `variable`/`instance` 环境，导入无法弥补。\n"
    )
    (PILOT / "import_recovery.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (PILOT / "import_recovery.json").write_text(
        json.dumps(
            {
                "split": args.split,
                "n": n,
                "baseline_incorrect_ok": base_ok,
                "gold_ok": gold_ok,
                "recovered": recovered,
                "by_type": {k: dict(v) for k, v in by_type.items()},
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nbaseline_incorrect_ok={base_ok}/{n}  gold_ok={gold_ok}/{n}  recovered={recovered}")
    print(f"wrote {PILOT/'import_recovery.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
