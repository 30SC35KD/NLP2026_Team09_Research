#!/usr/bin/env python3
"""VGFA Phase 0B: prepare splits + train M0 (APRIL SFT) end to end.

Implements the plan's §11.1-§11.2 and §9.1 with the three corrections the
Phase 0 measurements require:

* ``root_id`` = sha256 of the *correct proof text* (measured to have **zero**
  cross-split overlap), optionally combined with the frozen theorem header --
  not the raw ``src_hash``, which collides across splits in name only and is
  weak within a split (1,200 values for 11,098 records).
* ``max_seq_length`` defaults to **1536**, because 2048 truncates 39% of the
  template-rendered samples and 1536 keeps 2.28GB of VRAM headroom.
* records whose frozen theorem header differs between ``incorrect_proof`` and
  ``correct_proof`` are quarantined instead of being used as a supervised pair.

Usage:
    # 1. materialise splits
    python scripts/08_vgfa_prepare.py split --train-n 4000 --out data/vgfa
    # 2. short M0 run to prove the pipeline works
    python scripts/09_vgfa_train_m0.py --data data/vgfa --max-steps 20
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|noncomputable|unsafe|partial)\s+)*"
    r"(theorem|lemma|example|def|abbrev|instance|structure|inductive|class)\b",
    re.MULTILINE,
)

PROMPT = """System: You are repairing a Lean 4 proof. Preserve the theorem statement, imports and all surrounding definitions. Do not use sorry, admit, or new axioms. Return a single complete Lean code block without commentary.

User:
Incorrect Lean file:
```lean
{bad}
```

Lean error:
{err}

Proof state:
{state}

Assistant:
```lean
{good}
```"""


def has_imports(src: str) -> bool:
    return any(l.startswith("import ") for l in src.split("\n\n", 1)[0].splitlines())


def frozen_header(src: str) -> str | None:
    m = DECL_RE.search(src)
    if not m:
        return None
    tail = src[m.start():]
    if len(DECL_RE.findall(tail)) > 1:
        return None
    end = None
    for mm in re.finditer(r":=|\bwhere\b", tail):
        end = mm.start()
        break
    if end is None:
        return None
    h = tail[:end]
    if ":" not in h:
        return None
    return re.sub(r"\s+", " ", h).strip()


def render(r: dict) -> str:
    return PROMPT.format(
        bad=r["incorrect_proof"],
        err=(r.get("error") or "")[:2000],
        state=(r.get("state_at_error") or "")[:2000],
        good=r["correct_proof"],
    )


def scan(split: str) -> list[dict]:
    out = []
    for t in ("thme", "tme", "lme", "mlme"):
        p = RAW / split / f"{t}_{split}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            r["_type"] = t
            r["_split"] = split
            out.append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["split"])
    ap.add_argument("--out", default="data/vgfa")
    ap.add_argument("--train-n", type=int, default=4000)
    ap.add_argument("--val-n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-tokens", type=int, default=1536)
    ap.add_argument("--tokenizer", default="Qwen/Qwen2.5-Coder-1.5B-Instruct")
    args = ap.parse_args()

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.tokenizer)
    outdir = ROOT / args.out
    outdir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    stats: dict = {}
    train_rows = scan("train")
    print(f"train records scanned: {len(train_rows)}")

    def build(rows: list[dict], name: str, limit: int | None) -> dict:
        kept, drops = [], {"not_self_contained": 0, "header_mismatch": 0,
                           "header_unextractable": 0, "too_long": 0}
        # deterministic order before any limit so the split is reproducible
        rows = sorted(rows, key=lambda r: hashlib.sha256(
            r["correct_proof"].encode()).hexdigest())
        for r in rows:
            if not has_imports(r["incorrect_proof"]):
                drops["not_self_contained"] += 1
                continue
            hi, hg = frozen_header(r["incorrect_proof"]), frozen_header(r["correct_proof"])
            if hi is None or hg is None:
                drops["header_unextractable"] += 1
                continue
            if hi != hg:
                drops["header_mismatch"] += 1
                continue
            text = render(r)
            n = len(tok(text, truncation=False)["input_ids"])
            if n > args.max_tokens:
                drops["too_long"] += 1
                continue
            kept.append({
                "sample_id": hashlib.sha256(
                    f"{r['incorrect_proof']}\x00{r['_type']}".encode()).hexdigest(),
                "root_id": hashlib.sha256(r["correct_proof"].encode()).hexdigest(),
                "header_id": hashlib.sha256(hi.encode()).hexdigest(),
                "split": name,
                "error_type": r["_type"],
                "source": r.get("source"),
                "n_tokens": n,
                "n_lines_incorrect": len(r["incorrect_proof"].splitlines()),
                "text": text,
            })
            if limit and len(kept) >= limit:
                break
        return {"kept": kept, "drops": drops}

    # ---- A / B split by root_id (no theorem may appear in both) ----
    cache = outdir / f"train_pool_{args.max_tokens}.jsonl"
    if cache.exists():
        pool = [json.loads(l) for l in cache.open(encoding="utf-8")]
        built = {"kept": pool, "drops": json.loads(
            (outdir / f"train_pool_{args.max_tokens}.drops.json").read_text()
        )}
        print(f"loaded cached pool: {len(pool)}  drops={built['drops']}")
    else:
        built = build(train_rows, "train", None)
        pool = built["kept"]
        with cache.open("w", encoding="utf-8") as f:
            for r in pool:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        (outdir / f"train_pool_{args.max_tokens}.drops.json").write_text(
            json.dumps(built["drops"], indent=2)
        )
    print(f"train usable after filters: {len(pool)}  drops={built['drops']}")
    roots = sorted({r["root_id"] for r in pool})
    rng.shuffle(roots)
    n_a = max(1, int(len(roots) * 0.8))
    roots_a, roots_b = set(roots[:n_a]), set(roots[n_a:])
    A = [r for r in pool if r["root_id"] in roots_a]
    B = [r for r in pool if r["root_id"] in roots_b]
    rng.shuffle(A)
    A = A[: args.train_n]
    B = B[: args.train_n]

    def write(name: str, rows: list[dict]) -> None:
        p = outdir / f"{name}.jsonl"
        with p.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"  wrote {p}  n={len(rows)}")

    write("bootstrap_A", A)
    write("rollout_B", B)

    val = build(scan("val"), "val", args.val_n)
    test = build(scan("test"), "test", None)
    write("val", val["kept"][: args.val_n])
    write("test", test["kept"])

    # Leakage assertion: a root_id may repeat *within* one split (one correct
    # proof, several mutation variants -- that is expected and is exactly why
    # bootstrap/rollout must be split by root_id).  What must never happen is
    # the same root_id crossing two different splits.
    seen: dict[str, set[str]] = {}
    for name in ("bootstrap_A", "rollout_B", "val", "test"):
        for line in (outdir / f"{name}.jsonl").open(encoding="utf-8"):
            root = json.loads(line)["root_id"]
            seen.setdefault(root, set()).add(name)
    leaks = {r: sorted(s) for r, s in seen.items() if len(s) > 1}
    stats = {
        "train_scanned": len(train_rows),
        "train_usable": len(pool),
        "train_drops": built["drops"],
        "bootstrap_A": len(A),
        "bootstrap_B": len(B),
        "rollout_B": len(B),
        "val": len(val["kept"]),
        "test": len(test["kept"]),
        "val_drops": val["drops"],
        "test_drops": test["drops"],
        "unique_root_ids": len(seen),
        "root_ids_crossing_splits": len(leaks),
        "max_tokens": args.max_tokens,
        "seed": args.seed,
    }
    (outdir / "split_manifest.json").write_text(
        json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if leaks:
        print(f"!! LEAKAGE: {len(leaks)} root_ids cross splits")
        for r, s in list(leaks.items())[:5]:
            print("   ", r[:16], s)
        return 1
    print(f"\nno root_id crosses splits (unique roots = {len(seen)})")
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
