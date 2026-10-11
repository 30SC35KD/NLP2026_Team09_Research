#!/usr/bin/env python3
"""VGFA Phase 0A: the data/environment half of the go/no-go decision.

Answers every data-side question the new plan poses in §2, §4 and §9.1:

1. **Counts and schema** -- per split / per error type, from the JSONL files
   themselves (never from the dataset card).
2. **Task-identity feasibility** -- can the frozen theorem header be extracted
   unambiguously?  This gates the plan's `same_frozen_context_and_theorem`
   check, which is what makes `correct_proof` a legitimate target for a
   *generated* failure.
3. **Gold validity** -- does `correct_proof` actually elaborate (plan gate:
   >=95%)?
4. **Original-error reproducibility** -- does `incorrect_proof` still fail
   (plan gate: >=95%)?
5. **Replay** -- does the recorded edit replay exactly, i.e. is `correct_proof`
   genuinely the repair of `incorrect_proof`?
6. **Bypass scan on gold** -- `sorry` / `admit` / `sorryAx` in either proof.
7. **Cost inputs** -- proof length in lines (proxy for the truncation risk at
   `max_seq_length`) and measured Lean wall time.

Records are bucketed by *why* they can or cannot be used, because the plan's
95% gates behave very differently depending on the denominator: a gold that
fails to compile invalidates a record, while a record with no imports simply
cannot be a standalone compilation unit at all.

Outputs
-------
results/vgfa/phase0a_audit.md / .json / _raw.jsonl
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from align import extract_hunks, replay_patch  # noqa: E402
from verifier import environment_ready, find_cheating, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "results" / "vgfa"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]

DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|noncomputable|unsafe|partial)\s+)*"
    r"(theorem|lemma|example|def|abbrev|instance|structure|inductive|class)\b",
    re.MULTILINE,
)
IMPORT_RE = re.compile(r"^\s*import\s+\S+", re.MULTILINE)
# the signature of the first declaration, up to its proof/body introducer
HEADER_END_RE = re.compile(r":=\s*by\b|:=\s*$|:=|\bwhere\b|\bby\b")


def read_raw(split: str) -> list[dict]:
    rows = []
    for t in ERROR_TYPES:
        p = RAW / split / f"{t}_{split}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            r["_split"] = split
            r["_type"] = t
            rows.append(r)
    return rows


def count_imports(src: str) -> int:
    return len(IMPORT_RE.findall(src.split("\n\n", 1)[0]))


def decl_lines(src: str) -> list[int]:
    return [src[: m.start()].count("\n") + 1 for m in DECL_RE.finditer(src)]


def frozen_header(src: str) -> str | None:
    """Text of the first declaration's signature (up to `:= by` / `where`).

    Returns None when the structure is ambiguous, which is exactly the case the
    plan says must be excluded rather than guessed at with a regex.
    """
    m = DECL_RE.search(src)
    if not m:
        return None
    tail = src[m.start() :]
    if len(DECL_RE.findall(tail)) > 1:
        return None  # more than one declaration -> cannot freeze one header
    end = None
    for mm in re.finditer(r":=|\bwhere\b", tail):
        end = mm.start()
        break
    if end is None:
        return None
    header = tail[:end]
    # a header must contain the name and the type ascription
    if ":" not in header:
        return None
    return re.sub(r"\s+", " ", header).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-type", type=int, default=30)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--seed", type=int, default=20261009)
    ap.add_argument("--skip-performance", action="store_true",
                    help="apply only the cheap structural checks")
    args = ap.parse_args()

    ready, why = environment_ready()
    print(f"environment_ready={ready} ({why})")
    if not ready:
        return 2

    OUT.mkdir(parents=True, exist_ok=True)

    # ---------- 1. full counts (no Lean) ----------
    counts: dict = {}
    all_rows: list[dict] = []
    for split in ("val", "test"):
        rows = read_raw(split)
        per_type = collections.Counter(r["_type"] for r in rows)
        counts[split] = {"total": len(rows), "by_type": dict(per_type)}
        all_rows += rows
    print("counts:", json.dumps(counts))
    (OUT / "phase0a_counts.json").write_text(
        json.dumps(counts, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ---------- 2. structural screen on the whole sample (cheap) ----------
    # deterministic subsample for the expensive Lean stage
    rng = random.Random(args.seed)
    pool: list[dict] = []
    for split in ("val", "test"):
        for t in ERROR_TYPES:
            sub = [r for r in all_rows if r["_split"] == split and r["_type"] == t]
            rng.shuffle(sub)
            pool += sub[: args.per_type]
    print(f"sampled {len(pool)} records for the expensive stage")

    def structural(r: dict) -> dict:
        inc, gold = r["incorrect_proof"], r["correct_proof"]
        n_imp = count_imports(inc)
        d_inc, d_gold = decl_lines(inc), decl_lines(gold)
        hunks = extract_hunks(inc, gold)
        return {
            "sample_id": hashlib.sha256(
                f"{inc}\x00{r['_type']}".encode()
            ).hexdigest(),
            "split": r["_split"],
            "error_type": r["_type"],
            "src_hash": str(r.get("src_hash")),
            "n_lines_incorrect": len(inc.splitlines()),
            "n_lines_correct": len(gold.splitlines()),
            "n_imports": n_imp,
            "self_contained": n_imp > 0,
            "n_decls_incorrect": len(d_inc),
            "n_decls_correct": len(d_gold),
            "single_decl": len(d_inc) == 1 and len(d_gold) == 1,
            "header_extractable": frozen_header(inc) is not None
            and frozen_header(gold) is not None,
            "headers_equal": (
                frozen_header(inc) is not None
                and frozen_header(inc) == frozen_header(gold)
            ),
            "n_hunks": len(hunks),
            "replay_exact": replay_patch(inc, hunks) == gold,
            "bypass_incorrect": find_cheating(inc),
            "bypass_correct": find_cheating(gold),
            "dataset_line": r.get("line"),
        }

    struct = [structural(r) for r in pool]

    # ---------- 3. expensive Lean stage ----------
    if not args.skip_performance:
        def lean_check(item):
            r, s = item
            if not s["self_contained"]:
                return {**s, "gold_ok": None, "incorrect_fails": None,
                        "lean_status": "not_self_contained", "seconds": 0.0}
            vg = verify_source(r["correct_proof"], timeout=args.timeout)
            if not vg.ok:
                return {**s, "gold_ok": False, "incorrect_fails": None,
                        "lean_status": "gold_invalid", "seconds": round(vg.wall_seconds, 1),
                        "gold_error": (vg.error_messages[0][:150] if vg.error_messages else "")}
            vi = verify_source(r["incorrect_proof"], timeout=args.timeout)
            return {**s, "gold_ok": True, "incorrect_fails": (not vi.ok),
                    "lean_status": "ok" if not vi.ok else "incorrect_unexpectedly_passed",
                    "seconds": round(vg.wall_seconds + vi.wall_seconds, 1),
                    "incorrect_error": (vi.error_messages[0][:150] if vi.error_messages else ""),
                    "incorrect_error_lines": vi.error_lines[:5]}

        raw_path = OUT / "phase0a_raw.jsonl"
        raw_path.unlink(missing_ok=True)
        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            for i, out in enumerate(ex.map(lean_check, zip(pool, struct)), 1):
                results.append(out)
                with raw_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(out, ensure_ascii=False) + "\n")
                print(f"[{i}/{len(pool)}] {out['split']}/{out['error_type']:5s} "
                      f"self={int(out['self_contained'])} gold={out['gold_ok']} "
                      f"inc_fails={out['incorrect_fails']} {out['seconds']}s")
    else:
        results = struct

    # ---------- 4. summary ----------
    n = len(results)
    sc = [r for r in results if r["self_contained"]]
    summary: dict = {
        "n_sampled": n,
        "self_contained_n": len(sc),
        "self_contained_rate": len(sc) / n if n else None,
        "single_decl_rate": sum(1 for r in results if r["single_decl"]) / n,
        "header_extractable_rate": sum(1 for r in results if r["header_extractable"]) / n,
        "headers_equal_rate": sum(1 for r in results if r["headers_equal"]) / n,
        "replay_exact_rate": sum(1 for r in results if r["replay_exact"]) / n,
        "bypass_in_gold": sum(1 for r in results if r["bypass_correct"]),
        "bypass_in_incorrect": sum(1 for r in results if r["bypass_incorrect"]),
    }
    if not args.skip_performance:
        checked = [r for r in results if r.get("gold_ok") is not None]
        gold_ok = sum(1 for r in checked if r["gold_ok"])
        fails = [r for r in checked if r.get("incorrect_fails") is not None]
        inc_fail = sum(1 for r in fails if r["incorrect_fails"])
        secs = [r["seconds"] for r in checked if r["seconds"]]
        summary.update({
            "lean_checked_n": len(checked),
            "gold_ok": gold_ok,
            "gold_ok_rate_on_checked": gold_ok / len(checked) if checked else None,
            "gold_ok_rate_on_all": gold_ok / n if n else None,
            "incorrect_checked_n": len(fails),
            "incorrect_fails": inc_fail,
            "incorrect_fails_rate": inc_fail / len(fails) if fails else None,
            "median_seconds_per_record": (
                sorted(secs)[len(secs) // 2] if secs else None
            ),
        })

    # per-type breakdown of the decisive numbers
    by_type: dict = {}
    for t in ERROR_TYPES:
        sub = [r for r in results if r["error_type"] == t]
        if not sub:
            continue
        s = [r for r in sub if r["self_contained"]]
        ck = [r for r in s if r.get("gold_ok") is not None]
        by_type[t] = {
            "n": len(sub),
            "self_contained": len(s),
            "gold_ok": sum(1 for r in ck if r["gold_ok"]),
            "incorrect_fails": sum(
                1 for r in s if r.get("incorrect_fails") is True
            ),
            "median_lines_incorrect": sorted(
                r["n_lines_incorrect"] for r in sub
            )[len(sub) // 2],
            "header_extractable": sum(1 for r in sub if r["header_extractable"]),
            "replay_exact": sum(1 for r in sub if r["replay_exact"]),
        }
    summary["by_type"] = by_type

    md = ["# VGFA Phase 0A 审计：数据与环境侧的可决策证据\n"]
    md.append(
        "对应新计划 §2（数据与环境校验）、§4（参考证明可作训练 target 的前提）、"
        "§9.1（`root_id` 与字段规范）。全部数字来自本环境实测。\n"
    )
    md.append("## 1. 计数（逐文件读取，非数据卡）\n")
    md.append("| split | thme | tme | lme | mlme | 合计 |")
    md.append("|---|---:|---:|---:|---:|---:|")
    for split, c in counts.items():
        bt = c["by_type"]
        md.append(
            f"| {split} | {bt.get('thme',0)} | {bt.get('tme',0)} | "
            f"{bt.get('lme',0)} | {bt.get('mlme',0)} | {c['total']} |"
        )
    md.append("\n## 2. 结构性校验（计划 §4 的前提）\n")
    md.append(f"- 自包含（自带 import）：**{summary['self_contained_n']}/{n} = "
              f"{100*summary['self_contained_rate']:.1f}%**")
    md.append(f"- 单一声明（可冻结 header）：{100*summary['single_decl_rate']:.1f}%")
    md.append(f"- header 可稳定提取：{100*summary['header_extractable_rate']:.1f}%")
    md.append(f"- **incorrect 与 correct 的 header 完全一致："
              f"{100*summary['headers_equal_rate']:.1f}%**")
    md.append(f"- edit 回放精确：{100*summary['replay_exact_rate']:.1f}%")
    md.append(f"- gold 中检出绕过标记：{summary['bypass_in_gold']} 条；"
              f"incorrect 中：{summary['bypass_in_incorrect']} 条")
    if not args.skip_performance:
        md.append("\n## 3. Lean 验证门槛（计划 §2）\n")
        md.append(f"- 实际送 Lean 的记录：{summary['lean_checked_n']}（仅自包含）")
        md.append(f"- **gold 可验证：{summary['gold_ok']}/{summary['lean_checked_n']} = "
                  f"{100*(summary['gold_ok_rate_on_checked'] or 0):.1f}%**（门槛 95%）")
        md.append(f"- **incorrect 仍失败：{summary['incorrect_fails']}/"
                  f"{summary['incorrect_checked_n']} = "
                  f"{100*(summary['incorrect_fails_rate'] or 0):.1f}%**（门槛 95%）")
        md.append(f"- 中位每条耗时（gold+incorrect 两次验证）："
                  f"{summary['median_seconds_per_record']} 秒")
    md.append("\n## 4. 按类型分解\n")
    md.append("| type | n | 自包含 | gold 通过 | incorrect 失败 | 中位行数 | header 可提取 | 回放精确 |")
    md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for t, v in by_type.items():
        md.append(
            f"| {t} | {v['n']} | {v['self_contained']} | {v['gold_ok']} | "
            f"{v['incorrect_fails']} | {v['median_lines_incorrect']} | "
            f"{v['header_extractable']} | {v['replay_exact']} |"
        )
    md.append(
        "\n## 5. 判读\n\n"
        "- **gold 可验证率的分母必须限定在自包含子集**；全量口径会被不自包含的片段拉低，"
        "从而误判为环境故障（见 `gold_verify.md` 的同结论）。\n"
        "- **header 一致性是 `correct_proof` 能作为生成失败之 target 的前提**。"
        "若该比率高，计划 §4 的第 2 条前提成立。\n"
        "- 中位行数与耗时决定 `max_seq_length` 与整体验证预算。\n"
    )
    (OUT / "phase0a_audit.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "phase0a_audit.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("\n" + json.dumps({k: v for k, v in summary.items() if k != "by_type"},
                            indent=2, ensure_ascii=False))
    print(f"\nwrote {OUT/'phase0a_audit.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
