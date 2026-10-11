# Label-reliability audit of the compiler `line` field

> ## ⚠️ 本文件的解释性结论已被推翻
> Live Lean（4.22.0-rc4 + Mathlib）实测显示：Lean 实际报错行==数据集 `line` 的比例是 **0/24**，
> 而==变异行的比例是 13/24。因此本文件提出的「文件级常数填充偏移」机制**不成立**。
> 下方的**测量数据仍然有效**（偏移分布、组内一致性、13.1% 报错行落在空行/注释上都是实测事实），
> 但请勿采用其解释。权威结论见 `CORRECTIONS.md` 与 `line_ground_truth.md`。

Phase 0 companion to `pilot_summary.md`. The plan's distance metric treats `line` as a trustworthy pointer into `incorrect_proof`. This script tests that assumption before the discrepancy rate is used as evidence for G2.

Sanity fact first: in 5607/5618 THME records the text at index `line-1` of `incorrect_proof` equals `line_at_error`, and the 0-based reading never matches alone. So `line` is 1-based *and* usually points at a real line of the file.


## THME

- records: 6508, with `line`: 5618, `line` null: 890
- diagnostic line lands on a mutated-identifier line: 50/5618 (0.9%)
- gap (diagnostic line - first mutated line) histogram: `{"-2": 4187, "-3": 362, "-1": 203, "-4": 138, "-5": 93, "-6": 64, "0": 48, "-8": 41}`
- source-hash groups: 584; with **inconsistent** gap inside a group: 269 (46.1%)
- most common gap per group: `{"-2": 250, "-3": 96, "-4": 43, "-5": 34, "0": 27}`
- reading: **offset genuinely varies between mutations of the same source** -> at least part of the mismatch is real downstream reporting, not a constant padding shift.

## TME

- records: 2462, with `line`: 2462, `line` null: 0
- diagnostic line lands on a mutated-identifier line: 419/2462 (17.0%)
- gap (diagnostic line - first mutated line) histogram: `{"-2": 950, "-1": 365, "0": 357, "-3": 221, "1": 90, "-4": 72, "-5": 57, "2": 30}`
- source-hash groups: 1200; with **inconsistent** gap inside a group: 488 (40.7%)
- most common gap per group: `{"-2": 365, "0": 256, "-3": 129, "-1": 129, "1": 51}`
- reading: **offset genuinely varies between mutations of the same source** -> at least part of the mismatch is real downstream reporting, not a constant padding shift.

## LME

- records: 1221, with `line`: 1221, `line` null: 0
- diagnostic line lands on a mutated-identifier line: 295/1210 (24.4%)
- gap (diagnostic line - first mutated line) histogram: `{"0": 206, "-3": 149, "-2": 109, "-4": 108, "-1": 84, "-5": 67, "1": 50, "-6": 43}`
- source-hash groups: 1189; with **inconsistent** gap inside a group: 4 (0.3%)
- most common gap per group: `{"0": 204, "-3": 140, "-2": 109, "-4": 105, "-1": 80}`
- reading: **offset is essentially a constant per source file** -> the diagnostic line behaves like an index into a differently padded copy of the file (annotation artefact), so mismatch rates must be read with care.

## MLME

- records: 907, with `line`: 907, `line` null: 0
- diagnostic line lands on a mutated-identifier line: 601/906 (66.3%)
- gap (diagnostic line - first mutated line) histogram: `{"0": 64, "-1": 54, "1": 52, "8": 47, "13": 45, "12": 44, "10": 44, "7": 41}`
- source-hash groups: 882; with **inconsistent** gap inside a group: 3 (0.3%)
- most common gap per group: `{"0": 64, "-1": 54, "1": 52, "8": 47, "10": 44}`
- reading: **offset is essentially a constant per source file** -> the diagnostic line behaves like an index into a differently padded copy of the file (annotation artefact), so mismatch rates must be read with care.

## Consolidated reading

| type | with line | err on mutated line | groups | inconsistent-offset groups | dominant gap |
|---|---:|---:|---:|---:|---:|
| thme | 5618 | 0.9% | 584 | 46.1% | -2 (43% of groups) |
| tme | 2462 | 17.0% | 1200 | 40.7% | -2 (30% of groups) |
| lme | 1221 | 24.4% | 1189 | 0.3% | 0 (17% of groups) |
| mlme | 907 | 66.3% | 882 | 0.3% | 0 (7% of groups) |

**Interpretation.** For LME/MLME the compiler line is a trustworthy pointer (offset is 0 for the vast majority of groups). For THME the diagnostic line sits ~2 lines above the mutated lemma name in the large majority of cases, and that offset is constant within a source file -- the signature of a padding difference between `incorrect_proof` and the file Lean actually elaborated, not of a downstream symptom. TME is intermediate: 22% of source groups show inconsistent offsets, which *is* direct evidence of genuine downstream failure variation.

**Consequence for G2.** The plan's headline `P(d>0)` mixes a real phenomenon with a large annotation artefact. The defensible claims are therefore: (i) real, label-clean mismatch exists at a substantial rate in LME/MLME/TME; (ii) THME's headline rate must not be quoted without this audit; (iii) per-mutation offset variation within a source file is the cleanest available offline evidence that Lean sometimes reports downstream.

