#!/usr/bin/env python3
"""VGFA Phase 0B-2: what QLoRA configuration actually fits in 8GB?

The plan (§11.2) pre-commits to 4-bit QLoRA with ``max_seq_length: 2048``.  The
first measurement showed that is not automatically safe, so this sweep finds the
real frontier by measuring peak VRAM for a matrix of (seq_len, batch,
gradient_checkpointing) with the exact model the plan names.

Memory is freed and the CUDA allocator's peak stats are reset *before each
candidate*, so each row is that configuration's own peak rather than an
accumulation across rows.

Outputs
-------
results/vgfa/gpu_feasibility.md / .json
"""
from __future__ import annotations

import argparse
import gc
import json
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "vgfa"
MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"


def snap() -> dict:
    free, total = torch.cuda.mem_get_info()
    return {
        "alloc_gb": round(torch.cuda.memory_allocated() / 1e9, 2),
        "reserved_gb": round(torch.cuda.memory_reserved() / 1e9, 2),
        "free_gb": round(free / 1e9, 2),
        "total_gb": round(total / 1e9, 2),
    }


def make_sample(tok, n_tactics: int) -> str:
    body = "theorem t (a b : ℝ) (h : a = b) : a = b := by\n"
    body += "".join(
        f"  have h{i} : {i} + {i} = {2*i} := by ring\n" for i in range(n_tactics)
    )
    body += "  exact h\n"
    return body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="*", default=[
        # seq_len:batch:grad_ckpt
        "256:1:1", "512:1:1", "768:1:1", "1024:1:1", "1536:1:1", "2048:1:1",
        "2048:1:0",
    ])
    ap.add_argument("--steps", type=int, default=2)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--tactics", type=int, default=120)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    report = {
        "model": MODEL,
        "torch": torch.__version__,
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "initial": snap(),
        "candidates": [],
    }
    if not torch.cuda.is_available():
        print("no CUDA")
        return 2
    print(f"GPU {report['device']}  {report['initial']}")

    tok = AutoTokenizer.from_pretrained(MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    text = make_sample(tok, args.tactics)
    n_all = len(tok(text, truncation=False)["input_ids"])
    report["sample_full_tokens"] = n_all
    print(f"probe sample = {n_all} tokens")

    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    t0 = time.time()
    model = AutoModelForCausalLM.from_pretrained(
        MODEL, quantization_config=bnb, device_map={"": 0}
    )
    report["load_seconds"] = round(time.time() - t0, 1)
    report["after_load"] = snap()
    print(f"loaded {report['load_seconds']}s {report['after_load']}")

    lora = LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_r * 2, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
    )

    for spec in args.configs:
        seq_s, batch_s, ckpt_s = spec.split(":")
        seq, batch, ckpt = int(seq_s), int(batch_s), bool(int(ckpt_s))
        entry = {"seq_len": seq, "batch": batch, "grad_checkpointing": ckpt, "spec": spec}

        # fresh model state each candidate so memory is comparable
        del model
        gc.collect()
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        m = AutoModelForCausalLM.from_pretrained(
            MODEL, quantization_config=bnb, device_map={"": 0}
        )
        m = prepare_model_for_kbit_training(m, use_gradient_checkpointing=ckpt)
        if ckpt:
            m.gradient_checkpointing_enable()
            m.enable_input_require_grads()
        m = get_peft_model(m, lora)
        m.train()
        torch.cuda.reset_peak_memory_stats()
        entry["after_setup"] = snap()

        enc = tok(text, return_tensors="pt", truncation=True, max_length=seq)
        ids = enc["input_ids"].repeat(batch, 1).cuda()
        attn = enc["attention_mask"].repeat(batch, 1).cuda()
        lbl = ids.clone()
        entry["actual_tokens"] = int(ids.shape[1])
        opt = torch.optim.AdamW(
            [p for p in m.parameters() if p.requires_grad], lr=2e-4
        )
        try:
            tps = []
            for _ in range(args.steps):
                t = time.time()
                out = m(input_ids=ids, attention_mask=attn, labels=lbl)
                out.loss.backward()
                opt.step()
                opt.zero_grad(set_to_none=True)
                tps.append(time.time() - t)
            entry.update({
                "ok": True,
                "loss": round(float(out.loss.detach()), 4),
                "step_seconds_median": round(sorted(tps)[len(tps) // 2], 2),
                "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
                "peak_reserved_gb": round(torch.cuda.max_memory_reserved() / 1e9, 2),
                "headroom_gb": round(
                    report["initial"]["total_gb"]
                    - torch.cuda.max_memory_reserved() / 1e9, 2
                ),
            })
            print(f"{spec}: OK peak_alloc={entry['peak_alloc_gb']} "
                  f"peak_res={entry['peak_reserved_gb']} "
                  f"{entry['step_seconds_median']}s/step")
        except torch.cuda.OutOfMemoryError:
            entry.update({"ok": False, "error": "cuda_oom"})
            print(f"{spec}: OOM")
        except Exception as e:  # noqa: BLE001
            entry.update({"ok": False, "error": type(e).__name__, "detail": str(e)[:200]})
            print(f"{spec}: FAIL {type(e).__name__}: {str(e)[:120]}")
        report["candidates"].append(entry)
        del ids, attn, lbl, opt, m
        gc.collect()
        torch.cuda.empty_cache()

    ok = [c for c in report["candidates"] if c.get("ok")]
    total_gb = report["initial"]["total_gb"]
    safe = [c for c in ok if c["peak_reserved_gb"] < total_gb * 0.92]
    report["max_ok_seq_len"] = max((c["seq_len"] for c in ok), default=None)
    report["max_safe_seq_len"] = max((c["seq_len"] for c in safe), default=None)
    report["safe_specs"] = [c["spec"] for c in safe]

    md = ["# GPU 可行性实测：8GB 上真实的 QLoRA 配置边界\n"]
    md.append(f"- GPU：{report['device']}，总 VRAM **{total_gb} GB**")
    md.append(f"- 模型：`{MODEL}`（4-bit nf4，double quant，bf16 compute）+ LoRA r={args.lora_r}")
    md.append(f"- 加载耗时 {report['load_seconds']}s；加载后 {report['after_load']}")
    md.append(f"- 探测样本 {n_all} tokens\n")
    md.append("| seq_len | batch | grad ckpt | 结果 | loss | s/step | peak alloc | peak reserved | 余量 |")
    md.append("|---:|---:|:--:|:--:|---:|---:|---:|---:|---:|")
    for c in report["candidates"]:
        if c.get("ok"):
            md.append(
                f"| {c['seq_len']} | {c['batch']} | {int(c['grad_checkpointing'])} | ✅ | "
                f"{c['loss']} | {c['step_seconds_median']} | {c['peak_alloc_gb']} GB | "
                f"{c['peak_reserved_gb']} GB | {c['headroom_gb']} GB |"
            )
        else:
            md.append(
                f"| {c['seq_len']} | {c['batch']} | {int(c['grad_checkpointing'])} | "
                f"❌ {c.get('error')} | — | — | — | — | — |"
            )
    md.append(
        f"\n**结论**：能跑通的最大 seq_len = **{report['max_ok_seq_len']}**；"
        f"在预留 8% 余量下安全的 = **{report['max_safe_seq_len']}**。"
    )
    (OUT / "gpu_feasibility.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "gpu_feasibility.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nmax_ok={report['max_ok_seq_len']} max_safe={report['max_safe_seq_len']}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
