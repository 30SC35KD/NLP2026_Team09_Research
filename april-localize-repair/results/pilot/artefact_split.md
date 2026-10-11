# P0-C: splitting the G2 signal into artefact vs genuine drift

> ## ⚠️ 本文件基于已被推翻的前提
> 本文件假设「数据集 `line` 相对 `incorrect_proof` 存在文件级常数偏移」。
> Live Lean 实测（见 `CORRECTIONS.md`、`line_ground_truth.md`）显示 Lean 的实际报错行
> 与数据集 `line` 在 24/24 上不一致，且不服从常数偏移模型，因此
> **「offset 偏离组内主导值 ⇒ 真实漂移」这一推断无效**。
> 常数偏移的分类统计本身仍是实测事实，但不可用作真实漂移率的估计。

The plan's G2 rule is applied to the raw distance. This companion analysis tests how much of that raw signal survives once the constant-per-source offset is removed.


## THME  (n with line & locatable mutation: 5618)

- has_mutated_ident: 5618
- offset_is_group_dominant: 4398
- error_text_names_mutated_ident: 1866
- offset_deviates_within_source: 1185
- offset_positive_downstream: 152
- offset_exactly_zero: 48
- single_mutation_source: 35
- mean share of the dominant offset inside a source file: 0.844

## TME  (n with line & locatable mutation: 2462)

- offset_is_group_dominant: 1463
- offset_deviates_within_source: 614
- single_mutation_source: 385
- offset_exactly_zero: 357
- offset_positive_downstream: 224
- mean share of the dominant offset inside a source file: 0.802

## LME  (n with line & locatable mutation: 1210)

- single_mutation_source: 1181
- offset_positive_downstream: 366
- offset_exactly_zero: 206
- offset_is_group_dominant: 19
- offset_deviates_within_source: 10
- mean share of the dominant offset inside a source file: 0.998

## MLME  (n with line & locatable mutation: 906)

- single_mutation_source: 879
- offset_positive_downstream: 730
- offset_exactly_zero: 64
- offset_deviates_within_source: 19
- offset_is_group_dominant: 8
- mean share of the dominant offset inside a source file: 0.998

## Refined reading

- records with a usable line + locatable mutation: 10196
- offset != 0: 9521 (93.4%)
- offset deviates from its own source-file dominant offset: 3835 (37.6%) <- the only offline drift evidence

**Rule for the Go/No-Go.** Report the raw plan metric (it is what a model sees), but base the *scientific* claim on the deviation-within-source rate, because a constant per-file offset is an annotation property, not Lean behaviour. Even under the strict reading the phenomenon is present in the thousands of records, so G2 is not carried by artefacts alone -- but the headline number must not be the raw one.

