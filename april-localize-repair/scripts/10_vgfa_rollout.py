#!/usr/bin/env python3
"""VGFA Phase 0C: rollout M0 and measure the usable-failure funnel.

This answers the go/no-go question directly: **after one repair attempt, how much
genuine training data does the model actually produce?**

For every input the model's first attempt ``a0`` is pushed through the five gates
from the plan §3:

    format   -> a complete Lean file can be extracted
    identity -> the frozen theorem header is unchanged from the input
    safe     -> no sorry / admit / sorryAx / new axiom
    failed   -> Lean rejects it (not a timeout, not an infra error)
    usable   -> the reference ``correct_proof`` itself passes in the same env
                (otherwise the pair has no valid training target)

Only ``usable`` attempts become training data in Phase 1.  Nothing is silently
dropped: every attempt is written with the gate it failed at.

Outputs
-------
results/vgfa/rollout_funnel.md / .json / _raw.jsonl
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from verifier import environment_ready, find_cheating, verify_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "vgfa"
MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"

DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|noncomputable|unsafe|partial)\s+)*"
    r"(theorem|lemma|example|def|abbrev|instance|structure|inductive|class)\b",
    re.MULTILINE,
)
FENCE_RE = re.compile(r"```(?:lean|Lean)?\s*\n(.*?)```", re.DOTALL)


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
    if end is None or ":" not in tail[:end]:
        return None
    return re.sub(r"\s+", " ", tail[:end]).strip()


def extract_lean(raw: str) -> str | None:
    """Pull the Lean file out of the model's reply; None if unusable."""
    if not raw or not raw.strip():
        return None
    fences = FENCE_RE.findall(raw)
    if fences:
        body = max(fences, key=len)
    else:
        # tolerate a reply that is bare Lean without fences, but only if it
        # actually looks like Lean rather than prose
        if DECL_RE.search(raw) and ("import " in raw or ":= by" in raw or ":=by" in raw):
            body = raw
        else:
            return None
    body = body.strip("\n")
    return body if body.strip() else None


def build_prompt(r: dict) -> str:
    return (
        "System: You are repairing a Lean 4 proof. Preserve the theorem statement, "
        "imports and all surrounding definitions. Do not use sorry, admit, or new "
        "axioms. Return a single complete Lean code block without commentary.\n\n"
        "User:\nIncorrect Lean file:\n```lean\n" + r["incorrect_proof"] + "\n```\n\n"
        "Lean error:\n" + (r.get("error") or "")[:2000] + "\n\n"
        "Proof state:\n" + (r.get("state_at_error") or "")[:2000] + "\n\nAssistant:\n"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/vgfa")
    ap.add_argument("--file", default="rollout_B.jsonl")
    ap.add_argument("--adapter", default="checkpoints/m0_full")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--max-new-tokens", type=int, default=1024)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    ready, why = environment_ready()
    print(f"environment_ready={ready} ({why})")
    if not ready:
        return 2

    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    OUT.mkdir(parents=True, exist_ok=True)

    # ---- index the raw training records by sample_id -------------------------
    # The split files store ids/metadata only, so the raw proof text is recovered
    # here.  This is also the only place the reference proofs are read.
    raw_by_id: dict[str, dict] = {}
    for t in ("thme", "tme", "lme", "mlme"):
        p = ROOT / "data" / "raw" / "train" / f"{t}_train.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            r = json.loads(line)
            sid = hashlib.sha256(f"{r['incorrect_proof']}\x00{t}".encode()).hexdigest()
            raw_by_id[sid] = r
    print(f"raw index: {len(raw_by_id)}")

    inc_text = {sid: r["incorrect_proof"] for sid, r in raw_by_id.items()}
    gold_text = {sid: r["correct_proof"] for sid, r in raw_by_id.items()}

    subset = []
    missing = 0
    for line in (ROOT / args.data / args.file).open(encoding="utf-8"):
        row = json.loads(line)
        rec = raw_by_id.get(row["sample_id"])
        if rec is None:
            missing += 1
            continue
        rec = dict(rec)
        rec["sample_id"] = row["sample_id"]
        rec["root_id"] = row["root_id"]
        rec["error_type"] = row["error_type"]
        subset.append(rec)
    if missing:
        print(f"WARNING: {missing} rollout ids not found in raw train files")
    subset = subset[: args.limit]
    print(f"rollout inputs: {len(subset)}")

    # ---- load M0 ----
    tok = AutoTokenizer.from_pretrained(MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    t0 = time.time()
    base = AutoModelForCausalLM.from_pretrained(
        MODEL,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True,
        ),
        device_map={"": 0},
    )
    model = PeftModel.from_pretrained(base, str(ROOT / args.adapter))
    model.eval()
    print(f"M0 loaded in {time.time()-t0:.1f}s from {args.adapter}")

    # ---- 1. generate one deterministic attempt per input ----
    raw_path = OUT / "rollout_raw.jsonl"
    raw_path.unlink(missing_ok=True)
    attempts = []
    gen_t0 = time.time()
    for i, rec in enumerate(subset, 1):
        prompt = build_prompt(rec)
        enc = tok(prompt, return_tensors="pt", truncation=True, max_length=1536).to("cuda")
        with torch.no_grad():
            out = model.generate(
                **enc, max_new_tokens=args.max_new_tokens, do_sample=False,
                pad_token_id=tok.pad_token_id,
            )
        reply = tok.decode(out[0][enc["input_ids"].shape[1]:], skip_special_tokens=True)
        att = {
            "sample_id": rec["sample_id"], "root_id": rec["root_id"],
            "error_type": rec["error_type"], "input_tokens": int(enc["input_ids"].shape[1]),
            "reply": reply, "extracted": extract_lean(reply),
        }
        attempts.append(att)
        with raw_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(att, ensure_ascii=False) + "\n")
        if i % 25 == 0 or i == len(subset):
            print(f"  generated {i}/{len(subset)}  ({time.time()-gen_t0:.0f}s)")
    print(f"generation done in {time.time()-gen_t0:.0f}s "
          f"({(time.time()-gen_t0)/max(1,len(subset)):.1f}s each)")

    # ---- 2. Lean gates (parallel) ----
    def gate(att):
        sid = att["sample_id"]
        res = dict(att)
        res["cheating"] = find_cheating(att["extracted"]) if att["extracted"] else None
        if not att["extracted"]:
            res.update({"status": "format_invalid", "format_ok": False,
                        "identity_ok": None, "safe_ok": None, "lean_ok": None})
            return res
        h_in = frozen_header(inc_text.get(sid, ""))
        h_gen = frozen_header(att["extracted"])
        res["format_ok"] = True
        res["identity_ok"] = (h_in is not None and h_gen is not None and h_in == h_gen)
        res["header_in"] = (h_in or "")[:120]
        res["header_gen"] = (h_gen or "")[:120]
        if not res["identity_ok"]:
            res.update({"status": "task_changed", "safe_ok": None, "lean_ok": None})
            return res
        if res["cheating"]:
            res.update({"status": "bypass", "safe_ok": False, "lean_ok": None})
            return res
        res["safe_ok"] = True
        v = verify_source(att["extracted"], timeout=args.timeout)
        res["lean_seconds"] = round(v.wall_seconds, 1)
        res["lean_errors"] = v.error_lines[:5]
        res["lean_msg"] = v.error_messages[0][:200] if v.error_messages else ""
        if v.timed_out:
            res.update({"status": "timeout", "lean_ok": None})
            return res
        if v.ok:
            res.update({"status": "passed_first_try", "lean_ok": True})
            return res
        res["lean_ok"] = False
        res["status"] = "failed_awaiting_reference_check"
        return res

    results = []
    gate_t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, res in enumerate(ex.map(gate, attempts), 1):
            results.append(res)
            if i % 25 == 0 or i == len(attempts):
                print(f"  gated {i}/{len(attempts)}  ({time.time()-gate_t0:.0f}s)")
    print(f"gates done in {time.time()-gate_t0:.0f}s")

    # ---- 3. reference check for the candidates (only those that failed) ----
    ref_cache: dict[str, bool] = {}
    need_ref = [r for r in results if r["status"] == "failed_awaiting_reference_check"]
    print(f"checking reference proof for {len(set(x['root_id'] for x in need_ref))} roots")
    roots = {x["root_id"]: x["sample_id"] for x in need_ref}
    for j, (root, sid) in enumerate(roots.items(), 1):
        gold = gold_text.get(sid)
        if gold is None:
            ref_cache[root] = False
            continue
        v = verify_source(gold, timeout=args.timeout)
        ref_cache[root] = bool(v.ok)
        if j % 10 == 0:
            print(f"  ref {j}/{len(roots)}")

    for r in results:
        if r["status"] == "failed_awaiting_reference_check":
            r["reference_ok"] = ref_cache.get(r["root_id"], False)
            r["status"] = "usable_failure" if r["reference_ok"] else "reference_invalid"

    # ---- 4. funnel summary ----
    n = len(results)
    def cnt(pred): return sum(1 for r in results if pred(r))
    f_format = cnt(lambda r: r["format_ok"])
    f_identity = cnt(lambda r: r.get("identity_ok") is True)
    f_safe = cnt(lambda r: r.get("safe_ok") is True)
    f_failed = cnt(lambda r: r.get("lean_ok") is False)
    f_usable = cnt(lambda r: r["status"] == "usable_failure")
    passed = cnt(lambda r: r["status"] == "passed_first_try")
    status = collections.Counter(r["status"] for r in results)
    by_type = collections.defaultdict(lambda: collections.Counter())
    for r in results:
        by_type[r["error_type"]]["n"] += 1
        by_type[r["error_type"]]["usable"] += (r["status"] == "usable_failure")
        by_type[r["error_type"]]["passed"] += (r["status"] == "passed_first_try")

    summary = {
        "n_rollouts": n, "adapter": args.adapter, "file": args.file,
        "format_ok": f_format, "identity_ok": f_identity, "safe_ok": f_safe,
        "lean_failed": f_failed, "usable_failure": f_usable,
        "passed_first_try": passed,
        "usable_rate": f_usable / n if n else None,
        "status_counts": dict(status),
        "by_type": {k: dict(v) for k, v in by_type.items()},
        "gate_pass": f_usable >= 100,
        "threshold": ">=100 usable out of 500",
    }
    md = ["# VGFA Phase 0C：M0 首次尝试的可用失败漏斗\n"]
    md.append(f"- 模型：`{args.adapter}`（APRIL SFT 后的 M0）")
    md.append(f"- 输入：`data/vgfa/{args.file}` 的 {n} 条未见定理，temperature=0，单次尝试\n")
    md.append("| 门禁 | 通过数 | 占 500 的比例 |")
    md.append("|---|---:|---:|")
    md.append(f"| 1. 格式合法（能提取 Lean 文件） | {f_format} | {100*f_format/n:.1f}% |")
    md.append(f"| 2. 任务不变（定理签名未改） | {f_identity} | {100*f_identity/n:.1f}% |")
    md.append(f"| 3. 无 sorry/admit/新公理 | {f_safe} | {100*f_safe/n:.1f}% |")
    md.append(f"| 4. Lean 确认失败 | {f_failed} | {100*f_failed/n:.1f}% |")
    md.append(f"| **5. 参考证明可通过 → 可用失败** | **{f_usable}** | "
              f"**{100*(summary['usable_rate'] or 0):.1f}%** |")
    md.append(f"\n- 首次即通过（不构成训练数据）：**{passed}** "
              f"（{100*passed/n:.1f}%）")
    md.append(f"\n**Go/No-Go 闸门**：{summary['threshold']} → "
              f"实测 **{f_usable}/{n}** → **{'GO' if summary['gate_pass'] else 'NO-GO'}**")
    md.append("\n## 失败状态明细\n")
    md.append("| 状态 | 条数 |")
    md.append("|---|---:|")
    for k, v in status.most_common():
        md.append(f"| {k} | {v} |")
    md.append("\n## 按错误类型\n")
    md.append("| type | n | 可用失败 | 首次通过 |")
    md.append("|---|---:|---:|---:|")
    for t, c in by_type.items():
        md.append(f"| {t} | {c['n']} | {c['usable']} | {c['passed']} |")
    (OUT / "rollout_funnel.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "rollout_funnel.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("\n" + json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
