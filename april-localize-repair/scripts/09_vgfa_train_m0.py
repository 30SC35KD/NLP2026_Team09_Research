#!/usr/bin/env python3
"""VGFA Phase 0B: minimal QLoRA M0 training (APRIL SFT), verified end to end.

Deliberately small and inspectable: it exists to prove the pipeline runs and to
produce a real M0 checkpoint for the rollout stage, not to chase the paper's
numbers.

Configuration follows the three Phase 0 corrections:
  * 4-bit nf4 + LoRA on all attention/MLP projections,
  * gradient checkpointing **with** ``enable_input_require_grads`` (without it
    the same config OOMs at seq 1024),
  * ``max_seq_length`` 1536 by default (2048 only leaves 0.8GB headroom).

Outputs a checkpoint plus ``train_log.json`` with loss, throughput and peak VRAM.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = Path(__file__).resolve().parents[1]
MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"


class SftRows(Dataset):
    def __init__(self, path: Path, tok, max_len: int, limit: int | None):
        self.rows = []
        with path.open(encoding="utf-8") as f:
            for line in f:
                if limit is not None and len(self.rows) >= limit:
                    break
                self.rows.append(json.loads(line))
        self.tok = tok
        self.max_len = max_len

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict:
        text = self.rows[i]["text"]
        enc = self.tok(text, truncation=True, max_length=self.max_len,
                       padding=False, return_tensors=None)
        ids = enc["input_ids"]
        return {"input_ids": ids, "labels": list(ids), "attention_mask": [1] * len(ids)}


def collate(batch, pad_id: int):
    n = max(len(b["input_ids"]) for b in batch)
    ids, lbl, att = [], [], []
    for b in batch:
        pad = n - len(b["input_ids"])
        ids.append(b["input_ids"] + [pad_id] * pad)
        lbl.append(b["labels"] + [-100] * pad)
        att.append(b["attention_mask"] + [0] * pad)
    return {
        "input_ids": torch.tensor(ids, dtype=torch.long),
        "labels": torch.tensor(lbl, dtype=torch.long),
        "attention_mask": torch.tensor(att, dtype=torch.long),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/vgfa")
    ap.add_argument("--train-file", default="bootstrap_A.jsonl")
    ap.add_argument("--out", default="checkpoints/m0")
    ap.add_argument("--max-steps", type=int, default=20)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--max-seq-len", type=int, default=1536)
    ap.add_argument("--batch", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--save-every", type=int, default=100,
                    help="save a resumable checkpoint every N optimizer steps")
    ap.add_argument("--resume", action="store_true",
                    help="resume from outdir/checkpoint-last if present")
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    data = ROOT / args.data
    outdir = ROOT / args.out
    outdir.mkdir(parents=True, exist_ok=True)

    tok = AutoTokenizer.from_pretrained(MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    ds = SftRows(data / args.train_file, tok, args.max_seq_len, args.limit)
    dl = DataLoader(ds, batch_size=args.batch, shuffle=True,
                    collate_fn=lambda b: collate(b, tok.pad_token_id))
    print(f"train rows={len(ds)}  seq_len={args.max_seq_len}  "
          f"batch={args.batch}  grad_accum={args.grad_accum}  steps={args.max_steps}")

    bnb = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODEL, quantization_config=bnb, device_map={"": 0} if dev == "cuda" else None
    )
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_r * 2, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
    ))
    model.train()
    if dev == "cuda":
        torch.cuda.reset_peak_memory_stats()

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)
    log = {"model": MODEL, "rows": len(ds), "config": vars(args),
           "steps": [], "device": dev}
    t_start = time.time()
    step = 0
    losses = []

    # ---- resume support: this machine occasionally stalls on VRAM pressure, so
    # a long run must be restartable without losing the optimizer state ----
    resume_dir = outdir / "checkpoint-last"
    if args.resume and (resume_dir / "trainer_state.pt").exists():
        st = torch.load(resume_dir / "trainer_state.pt", map_location="cpu")
        model.load_adapter(resume_dir, adapter_name="default", is_trainable=True)
        opt.load_state_dict(st["optimizer"])
        step = int(st["step"])
        losses = list(st["losses"])
        log["steps"] = list(st.get("steps", []))
        print(f"resumed from {resume_dir} at step {step}")

    done = False
    while not done:
        for i, batch in enumerate(dl):
            batch = {k: v.to(dev) for k, v in batch.items()}
            t = time.time()
            res = model(**batch)
            (res.loss / args.grad_accum).backward()
            if (i + 1) % args.grad_accum == 0:
                opt.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                losses.append(float(res.loss.detach()))
                rec = {"step": step, "loss": round(losses[-1], 4),
                       "seconds": round(time.time() - t, 2),
                       "tokens": int(batch["input_ids"].numel())}
                log["steps"].append(rec)
                print(f"step {step}/{args.max_steps} loss={rec['loss']} "
                      f"{rec['seconds']}s tokens={rec['tokens']}")
                if step % args.save_every == 0:
                    resume_dir.mkdir(parents=True, exist_ok=True)
                    model.save_pretrained(resume_dir)
                    torch.save({"step": step, "optimizer": opt.state_dict(),
                                "losses": losses, "steps": log["steps"]},
                               resume_dir / "trainer_state.pt")
                    print(f"  [checkpoint saved at step {step}]")
                if step >= args.max_steps:
                    done = True
                    break
    log["wall_seconds"] = round(time.time() - t_start, 1)
    log["first_loss"] = losses[0] if losses else None
    log["last_loss"] = losses[-1] if losses else None
    if dev == "cuda":
        log["peak_alloc_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
        log["peak_reserved_gb"] = round(torch.cuda.max_memory_reserved() / 1e9, 2)
        log["vram_total_gb"] = round(torch.cuda.mem_get_info()[1] / 1e9, 2)

    model.save_pretrained(outdir)
    tok.save_pretrained(outdir)
    (outdir / "train_log.json").write_text(
        json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in log.items() if k != "steps"}, indent=2))
    print(f"\nsaved adapter -> {outdir}")
    if log.get("first_loss") is not None and log.get("last_loss") is not None:
        print(f"loss {log['first_loss']:.3f} -> {log['last_loss']:.3f}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
