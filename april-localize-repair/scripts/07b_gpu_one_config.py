#!/usr/bin/env python3
"""Measure peak VRAM for ONE (seq_len, batch, grad_ckpt) candidate.

Run as a separate process per candidate so a hang (which WSL exhibits instead of
a clean OOM once the unified memory pool is exhausted) can be bounded by the
caller's ``timeout`` and cannot wedge the whole sweep.

Prints a single JSON object on the last line.
"""
from __future__ import annotations

import argparse
import gc
import json
import time

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"


def snap():
    free, total = torch.cuda.mem_get_info()
    return {
        "alloc_gb": round(torch.cuda.memory_allocated() / 1e9, 2),
        "reserved_gb": round(torch.cuda.memory_reserved() / 1e9, 2),
        "free_gb": round(free / 1e9, 2),
        "total_gb": round(total / 1e9, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", type=int, required=True)
    ap.add_argument("--batch", type=int, default=1)
    ap.add_argument("--grad-ckpt", type=int, default=1)
    ap.add_argument("--steps", type=int, default=2)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--tactics", type=int, default=120)
    args = ap.parse_args()

    out = {"seq_len": args.seq, "batch": args.batch,
           "grad_checkpointing": bool(args.grad_ckpt)}
    if not torch.cuda.is_available():
        out.update({"ok": False, "error": "no_cuda"})
        print("RESULT " + json.dumps(out))
        return 2

    total_gb = snap()["total_gb"]
    out["vram_total_gb"] = total_gb

    tok = AutoTokenizer.from_pretrained(MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    body = "theorem t (a b : ℝ) (h : a = b) : a = b := by\n"
    body += "".join(f"  have h{i} : {i} + {i} = {2*i} := by ring\n"
                    for i in range(args.tactics))
    body += "  exact h\n"

    bnb = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True,
    )
    t0 = time.time()
    model = AutoModelForCausalLM.from_pretrained(
        MODEL, quantization_config=bnb, device_map={"": 0}
    )
    out["load_seconds"] = round(time.time() - t0, 1)
    out["after_load"] = snap()

    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=bool(args.grad_ckpt)
    )
    if args.grad_ckpt:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_r * 2, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
    ))
    model.train()
    torch.cuda.reset_peak_memory_stats()

    enc = tok(body, return_tensors="pt", truncation=True, max_length=args.seq)
    ids = enc["input_ids"].repeat(args.batch, 1).cuda()
    attn = enc["attention_mask"].repeat(args.batch, 1).cuda()
    lbl = ids.clone()
    out["actual_tokens"] = int(ids.shape[1])
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-4)

    try:
        tps = []
        for _ in range(args.steps):
            t = time.time()
            res = model(input_ids=ids, attention_mask=attn, labels=lbl)
            res.loss.backward()
            opt.step()
            opt.zero_grad(set_to_none=True)
            tps.append(time.time() - t)
        out.update({
            "ok": True,
            "loss": round(float(res.loss.detach()), 4),
            "step_seconds_median": round(sorted(tps)[len(tps) // 2], 2),
            "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
            "peak_reserved_gb": round(torch.cuda.max_memory_reserved() / 1e9, 2),
        })
        out["headroom_gb"] = round(total_gb - out["peak_reserved_gb"], 2)
    except torch.cuda.OutOfMemoryError:
        out.update({"ok": False, "error": "cuda_oom"})
    except Exception as e:  # noqa: BLE001
        out.update({"ok": False, "error": type(e).__name__, "detail": str(e)[:200]})
    print("RESULT " + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
