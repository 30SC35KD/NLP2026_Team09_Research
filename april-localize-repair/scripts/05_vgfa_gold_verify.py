#!/usr/bin/env python3
"""New-plan Phase 0A: does `correct_proof` really verify at the claimed rate?

The new plan's first go/no-go gate is "random 100-200 `correct_proof` in the
fixed environment, expect >= 95%, otherwise debug the environment first".
This measures that rate, and splits failures by *cause*, because the causes
have completely different consequences for the plan:

``verify_fail``     gold genuinely does not elaborate -> the label is unusable
``not_self_contained``  the record has no imports, so it cannot be a standalone
                    unit at all -> the record must be excluded from any Lean
                    -gated pipeline (this is a data property, not an env bug)

Both numbers matter: the plan assumes gold is a reliable training target for
*new* failures, which only holds where gold actually verifies.

Outputs
-------
results/vgfa/gold_verify.md / .json / _raw.jsonl
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from verifier import environment_ready, find_cheating, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "results" / "vgfa"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]


def has_imports(src: str) -> bool:
    return any(l.startswith("import ") for l in src.split("\n\n", 1)[0].splitlines())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-type", type=int, default=25)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=20261009)
    ap.add_argument("--only-self-contained", action="store_true",
                    help="skip records without imports instead of counting them")
    args = ap.parse_args()

    ready, why = environment_ready()
    print(f"environment_ready={ready} ({why})")
    if not ready:
        return 2

    rng = random.Random(args.seed)
    pool: list[dict] = []
    for split in ("val", "test"):
        for t in ERROR_TYPES:
            p = RAW / split / f"{t}_{split}.jsonl"
            if not p.exists():
                continue
            rows = []
            for line in p.open(encoding="utf-8"):
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
            rng.shuffle(rows)
            for r in rows[: args.per_type]:
                r["_split"] = split
                r["_type"] = t
                pool.append(r)
    print(f"sampled {len(pool)} records ({collections.Counter(r['_type'] for r in pool)})")

    OUT.mkdir(parents=True, exist_ok=True)
    raw_path = OUT / "gold_verify_raw.jsonl"
    raw_path.unlink(missing_ok=True)

    def work(item):
        r = item
        gold = r["correct_proof"]
        self_contained = has_imports(gold)
        if not self_contained and args.only_self_contained:
            return None
        vr = verify_source(gold, timeout=args.timeout)
        return {
            "sample_id": hashlib.sha256(
                f"{r['incorrect_proof']}\x00{r['_type']}".encode()
            ).hexdigest(),
            "split": r["_split"],
            "error_type": r["_type"],
            "src_hash": str(r.get("src_hash")),
            "n_lines": len(gold.splitlines()),
            "self_contained": self_contained,
            "gold_ok": vr.ok,
            "timed_out": vr.timed_out,
            "error_lines": vr.error_lines[:5],
            "error_message": (vr.error_messages[0][:200] if vr.error_messages else ""),
            "wall_seconds": round(vr.wall_seconds, 1),
            "cheating_tokens": find_cheating(gold),
        }

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, out in enumerate(ex.map(work, pool), 1):
            if out is None:
                continue
            results.append(out)
            with raw_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(out, ensure_ascii=False) + "\n")
            print(
                f"[{i}/{len(pool)}] {out['split']}/{out['error_type']:5s} "
                f"self={int(out['self_contained'])} gold_ok={int(out['gold_ok'])} "
                f"{out['wall_seconds']}s "
                f"{(out['error_message'] or '').splitlines()[0][:60] if out['error_message'] else ''}"
            )

    n = len(results)
    ok = sum(1 for r in results if r["gold_ok"])
    sc = [r for r in results if r["self_contained"]]
    sc_ok = sum(1 for r in sc if r["gold_ok"])
    nsc = [r for r in results if not r["self_contained"]]
    nsc_ok = sum(1 for r in nsc if r["gold_ok"])
    by_type = collections.defaultdict(lambda: [0, 0])
    for r in results:
        by_type[r["error_type"]][0] += 1
        by_type[r["error_type"]][1] += bool(r["gold_ok"])

    md = ["# 新计划 Phase 0A：`correct_proof` 真的能验证通过吗？\n"]
    md.append(
        "新计划 §2 的门槛是「随机 100–200 条 `correct_proof` 在固定环境中验证，"
        "建议 ≥95%，否则先排查环境」。本文件实测该比率，并按**失败原因**拆分，"
        "因为两类失败对计划的影响完全不同。\n"
    )
    md.append(f"- 抽样：{n} 条（val+test，四类均衡）")
    md.append(f"- **`correct_proof` 验证通过：{ok}/{n} = {100*ok/n:.1f}%**（门槛 95%）")
    md.append(
        f"- 其中**自包含**（自带 import）的 {len(sc)} 条：通过 {sc_ok}/{len(sc)} "
        f"= {100*sc_ok/len(sc):.1f}%"
    )
    md.append(
        f"- 其中**不自包含**的 {len(nsc)} 条：通过 {nsc_ok}/{len(nsc)} "
        f"= {100*nsc_ok/len(nsc) if nsc else 0:.1f}%（这类无法作为独立文件编译）"
    )
    md.append("\n| type | n | gold 通过 | 自包含 n | 自包含且通过 |")
    md.append("|---|---:|---:|---:|---:|")
    for t in ERROR_TYPES:
        sub = [r for r in results if r["error_type"] == t]
        if not sub:
            continue
        s = [r for r in sub if r["self_contained"]]
        md.append(
            f"| {t} | {len(sub)} | {sum(1 for r in sub if r['gold_ok'])} | "
            f"{len(s)} | {sum(1 for r in s if r['gold_ok'])} |"
        )
    fails = [r for r in results if not r["gold_ok"] and r["self_contained"]]
    if fails:
        md.append("\n**自包含但 gold 仍不通过的失败原因（前 10 条）**：\n")
        for r in fails[:10]:
            md.append(
                f"- `{r['split']}/{r['error_type']}` n={r['n_lines']}: "
                f"{(r['error_message'] or '').splitlines()[0][:110]}"
            )
    bypass = [r for r in results if r["cheating_tokens"]]
    md.append(f"\n- gold 中检出绕过标记（sorry/admit/sorryAx）的记录：{len(bypass)}")
    md.append(
        "\n**判读**：若「自包含」子集的通过率达到 95%，则门槛可以通过，"
        "但**可用的数据量必须按自包含比例折算**——不自包含的记录不能进入任何"
        "Lean 门禁的管线（含生成失败的校验与参考配对标）。\n"
    )
    (OUT / "gold_verify.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "gold_verify.json").write_text(
        json.dumps(
            {
                "n": n,
                "gold_ok": ok,
                "gold_ok_rate": ok / n if n else None,
                "self_contained": {
                    "n": len(sc),
                    "ok": sc_ok,
                    "rate": sc_ok / len(sc) if sc else None,
                },
                "not_self_contained": {
                    "n": len(nsc),
                    "ok": nsc_ok,
                    "rate": nsc_ok / len(nsc) if nsc else None,
                },
                "by_type": {k: {"n": v[0], "ok": v[1]} for k, v in by_type.items()},
                "bypass_in_gold": len(bypass),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nGOLD PASS: {ok}/{n} = {100*ok/n:.1f}%")
    print(f"  self-contained: {sc_ok}/{len(sc)}")
    print(f"  not self-contained: {nsc_ok}/{len(nsc)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
