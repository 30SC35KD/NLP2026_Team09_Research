#!/usr/bin/env python3
"""Phase 0 core question: how large is the compiler-line vs reference-edit gap?

The gap has to be decomposed, because the dataset's `line` field carries a
*file-constant* offset relative to ``incorrect_proof`` (see
``label_reliability.md``).  Two different quantities are therefore reported:

A. **Raw (as-shipped / model-visible) gap.**
   What a model sees if it trusts the dataset field literally.  This is the
   number that matters operationally, and it is contaminated by the offset.

B. **Offset-corrected gap.**
   For each source file, subtract the file's dominant offset from every one of
   its records, then re-measure the gap.  This removes the constant padding
   artefact and leaves the part that can actually reflect Lean behaviour.

The correction is only trustworthy where the offset really is constant inside a
file (LME/MLME).  For THME/TME the constancy assumption is weak, so the
corrected number there is an *estimate* and is labelled as such.

Distances are measured to the nearest line the reference edit touches.
Confidence intervals cluster-bootstrap on ``src_hash`` (the file), because the
artefact is a file-level property.

Outputs
-------
results/pilot/gap_decomposition.md
results/pilot/gap_decomposition.json
results/tables/gap_decomposition.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from metrics import clustered_bootstrap_ci, percentile  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PILOT = ROOT / "results" / "pilot"
TABLES = ROOT / "results" / "tables"
ERROR_TYPES = ["thme", "tme", "lme", "mlme"]


def mutation_lines(inc: list[str], cp: list[str], r: dict) -> list[int]:
    anchors: list[int] = []
    for key in ("incorrect_name", "correct_name"):
        nm = r.get(key)
        if nm:
            anchors += [i for i, l in enumerate(inc) if nm in l]
    if anchors:
        return anchors
    import difflib

    sm = difflib.SequenceMatcher(a=inc, b=cp, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            anchors += list(range(i1, max(i1 + 1, i2)))
    return anchors


def load(splits: list[str], et: str) -> list[dict]:
    out = []
    for s in splits:
        p = RAW / s / f"{et}_{s}.jsonl"
        if p.exists():
            for line in p.open(encoding="utf-8"):
                line = line.strip()
                if line:
                    out.append(json.loads(line))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", nargs="*", default=["val", "test"])
    ap.add_argument("--n-boot", type=int, default=2000)
    args = ap.parse_args()
    PILOT.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)

    report = ["# 核心问题：编译器报错位置与参考修改位置差多少？\n"]
    report.append(
        "本文件把差距拆成两个成分，因为数据集的 `line` 相对 `incorrect_proof` 带有"
        "**文件级常数偏移**（见 `label_reliability.md`）。混在一起报告会得到没有意义的数字。\n"
    )

    rows_all: list[dict] = []
    table: list[dict] = []
    per_type: dict = {}

    for et in ERROR_TYPES:
        recs = load(args.splits, et)
        recs_out: list[dict] = []
        offset_by_file: dict[str, list[int]] = collections.defaultdict(list)
        for r in recs:
            line = r.get("line")
            if line is None:
                continue
            inc = r["incorrect_proof"].splitlines()
            cp = r["correct_proof"].splitlines()
            ml = mutation_lines(inc, cp, r)
            if not ml:
                continue
            first = min(ml)
            recs_out.append(
                {
                    "src_hash": str(r.get("src_hash")),
                    "line0": line - 1,
                    "mutation0": first,
                    "mutation_lines": ml,
                    "n_lines": len(inc),
                    "error_type": et,
                }
            )
            offset_by_file[str(r.get("src_hash"))].append((line - 1) - first)

        # dominant offset per file (median is robust; mode is what we observed)
        dom: dict[str, int] = {}
        const_share: dict[str, float] = {}
        for h, offs in offset_by_file.items():
            c = collections.Counter(offs)
            dom[h] = c.most_common(1)[0][0]
            const_share[h] = c.most_common(1)[0][1] / len(offs)

        n_single = 0
        for x in recs_out:
            h = x["src_hash"]
            # single-mutation files carry no within-file information about the
            # artefact, so apply no correction (neutral) and flag them
            if len(offset_by_file[h]) <= 1:
                x["correction"] = 0
                x["corrected_by"] = "none_single_mutation_file"
                n_single += 1
            else:
                x["correction"] = dom[h]
                x["corrected_by"] = "file_dominant_offset"
            corr = x["line0"] - x["correction"]
            x["line0_corrected"] = corr
            ml = x["mutation_lines"]
            x["raw_gap"] = min(abs(x["line0"] - p) for p in ml)
            x["raw_signed"] = x["line0"] - min(ml)
            x["corr_gap"] = min(abs(corr - p) for p in ml)
            x["corr_signed"] = corr - min(ml)
            x["file_const_share"] = const_share[h]
            x["file_n_records"] = len(offset_by_file[h])

        def rate(subset, pred, label):
            if not subset:
                return None
            ci = clustered_bootstrap_ci(
                subset, pred, n_boot=args.n_boot, group_key="src_hash"
            )
            return {
                "label": label,
                "n": len(subset),
                "k": sum(1 for r in subset if pred(r)),
                "rate": ci["point"],
                "lo": ci["lo"],
                "hi": ci["hi"],
                "clusters": ci["n_clusters"],
            }

        raw_d0 = rate(recs_out, lambda r: r["raw_gap"] == 0, "raw d=0")
        raw_dpos = rate(recs_out, lambda r: r["raw_gap"] > 0, "raw d>0")
        cor_d0 = rate(recs_out, lambda r: r["corr_gap"] == 0, "corrected d=0")
        cor_dpos = rate(recs_out, lambda r: r["corr_gap"] > 0, "corrected d>0")
        cor_d2 = rate(recs_out, lambda r: r["corr_gap"] >= 2, "corrected d>=2")
        cor_down = rate(recs_out, lambda r: r["corr_signed"] > 0, "corrected downstream")
        cor_up = rate(recs_out, lambda r: r["corr_signed"] < 0, "corrected upstream")

        raw_gaps = [r["raw_gap"] for r in recs_out]
        cor_gaps = [r["corr_gap"] for r in recs_out]
        cor_signed = [r["corr_signed"] for r in recs_out]
        single = [r for r in recs_out if r["corrected_by"].startswith("none")]

        entry = {
            "error_type": et,
            "n": len(recs_out),
            "n_single_mutation_files_uncorrected": n_single,
            "raw_d0": raw_d0["rate"] if raw_d0 else None,
            "raw_dpos": raw_dpos["rate"] if raw_dpos else None,
            "raw_dpos_lo": raw_dpos["lo"] if raw_dpos else None,
            "raw_dpos_hi": raw_dpos["hi"] if raw_dpos else None,
            "corr_d0": cor_d0["rate"] if cor_d0 else None,
            "corr_dpos": cor_dpos["rate"] if cor_dpos else None,
            "corr_dpos_lo": cor_dpos["lo"] if cor_dpos else None,
            "corr_dpos_hi": cor_dpos["hi"] if cor_dpos else None,
            "corr_d2": cor_d2["rate"] if cor_d2 else None,
            "corr_downstream": cor_down["rate"] if cor_down else None,
            "corr_upstream": cor_up["rate"] if cor_up else None,
            "raw_gap_mean": sum(raw_gaps) / len(raw_gaps) if raw_gaps else None,
            "raw_gap_p50": percentile(raw_gaps, 0.5),
            "raw_gap_p90": percentile(raw_gaps, 0.9),
            "corr_gap_mean": sum(cor_gaps) / len(cor_gaps) if cor_gaps else None,
            "corr_gap_p50": percentile(cor_gaps, 0.5),
            "corr_gap_p90": percentile(cor_gaps, 0.9),
            "corr_gap_max": max(cor_gaps) if cor_gaps else None,
            "corr_signed_p50": percentile(cor_signed, 0.5),
            "file_offset_constancy_mean": (
                sum(const_share[h] for h in offset_by_file) / len(offset_by_file)
                if offset_by_file
                else None
            ),
        }
        per_type[et] = entry
        report.append(f"\n## {et.upper()}（n={entry['n']}）\n")
        report.append(
            f"- 原始（模型直接看到）：d=0 = {100*entry['raw_d0']:.1f}%，"
            f"d>0 = {100*entry['raw_dpos']:.1f}%，"
            f"平均 {entry['raw_gap_mean']:.2f} 行，中位数 {entry['raw_gap_p50']:.0f}，p90 {entry['raw_gap_p90']:.0f}"
        )
        report.append(
            f"- 扣除文件级常数偏移后：d=0 = {100*entry['corr_d0']:.1f}%，"
            f"d>0 = {100*entry['corr_dpos']:.1f}% "
            f"[{100*entry['corr_dpos_lo']:.1f}%, {100*entry['corr_dpos_hi']:.1f}%]，"
            f"平均 {entry['corr_gap_mean']:.2f} 行，中位数 {entry['corr_gap_p50']:.0f}，p90 {entry['corr_gap_p90']:.0f}，max {entry['corr_gap_max']:.0f}"
        )
        report.append(
            f"- 修正后方向：报在参考修改**下方**（真下游症状）{100*entry['corr_downstream']:.1f}%，"
            f"**上方** {100*entry['corr_upstream']:.1f}%"
        )
        report.append(
            f"- 偏移常数性（文件内主导偏移占比均值）：{entry['file_offset_constancy_mean']:.3f}"
            + ("　→ 可放心扣除此偏移" if entry["file_offset_constancy_mean"] > 0.9
               else "　→ 常数假设弱，修正值只能当估计")
        )
        report.append(
            f"- 无法修正的单变异文件记录：{n_single} / {entry['n']}"
        )
        table.append(entry)
        rows_all += recs_out

    # ---- overall ----
    def overall(subset, pred):
        ci = clustered_bootstrap_ci(subset, pred, n_boot=args.n_boot, group_key="src_hash")
        return ci

    n = len(rows_all)
    o_raw = overall(rows_all, lambda r: r["raw_gap"] > 0)
    o_cor = overall(rows_all, lambda r: r["corr_gap"] > 0)
    o_cor_down = overall(rows_all, lambda r: r["corr_signed"] > 0)
    cor_gaps = [r["corr_gap"] for r in rows_all]
    raw_gaps = [r["raw_gap"] for r in rows_all]
    strict = overall(
        rows_all,
        lambda r: r["corr_gap"] >= 2,
    )
    report.append("\n## 汇总（val+test，按 src_hash 聚类 bootstrap）\n")
    report.append(f"- 可用记录：{n}")
    report.append(
        f"- **原始 d>0 = {100*o_raw['point']:.1f}%** [{100*o_raw['lo']:.1f}%, {100*o_raw['hi']:.1f}%]"
        f"（这是模型按数据集字段字面执行时的失配率，含标注假象）"
    )
    report.append(
        f"- **扣除文件级常数偏移后 d>0 = {100*o_cor['point']:.1f}%** "
        f"[{100*o_cor['lo']:.1f}%, {100*o_cor['hi']:.1f}%]（可归因于行偏移之外的部分）"
    )
    report.append(
        f"- 修正后 d>=2 = {100*strict['point']:.1f}%；"
        f"报在参考修改下方（真下游）= {100*o_cor_down['point']:.1f}%"
    )
    report.append(
        f"- 修正后差距：平均 {sum(cor_gaps)/len(cor_gaps):.2f} 行，"
        f"中位数 {percentile(cor_gaps,0.5):.0f}，p90 {percentile(cor_gaps,0.9):.0f}，"
        f"p99 {percentile(cor_gaps,0.99):.0f}，max {max(cor_gaps)}"
    )
    report.append(
        f"- 原始差距：平均 {sum(raw_gaps)/len(raw_gaps):.2f} 行，"
        f"中位数 {percentile(raw_gaps,0.5):.0f}，p90 {percentile(raw_gaps,0.9):.0f}"
    )

    (PILOT / "gap_decomposition.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (PILOT / "gap_decomposition.json").write_text(
        json.dumps(
            {
                "per_type": per_type,
                "overall": {
                    "n": n,
                    "raw_dpos": o_raw["point"],
                    "raw_dpos_ci": [o_raw["lo"], o_raw["hi"]],
                    "corrected_dpos": o_cor["point"],
                    "corrected_dpos_ci": [o_cor["lo"], o_cor["hi"]],
                    "corrected_d2": strict["point"],
                    "corrected_downstream": o_cor_down["point"],
                    "corrected_gap_p50": percentile(cor_gaps, 0.5),
                    "corrected_gap_p90": percentile(cor_gaps, 0.9),
                    "corrected_gap_max": max(cor_gaps),
                },
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with (TABLES / "gap_decomposition.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0].keys()))
        w.writeheader()
        w.writerows(table)
    print("\n".join(report[-12:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
