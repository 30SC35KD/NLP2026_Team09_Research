# P0-E 决定性实验：Live Lean 站在哪一边？

对每条记录同时给出三个行号：数据集 `line`、Lean 4.22.0-rc4 实际报错行、参考修改所在的变异行。这直接判定 `label_reliability.md` 中的假象假说。

- 样本数：24
- **Lean 实际报错行 == 数据集 `line`：0/24**
- **Lean 实际报错行 == 变异行：13/24**

只看「数据集 line 与变异行不一致」的 offset 组（n=18）：Lean 支持数据集 = **0/18**，Lean 支持变异行 = 13/18

| split | type | kind | n_lines | dataset | mutation | lean error | lean==dataset | lean==mutation |
|---|---|---|---:|---:|---:|---:|:--:|:--:|
| val | thme | offset | 303 | 253 | 255 | 255 | False | True |
| test | thme | offset | 10 | 8 | 10 | 10 | False | True |
| val | thme | offset | 14 | 11 | 13 | 13 | False | True |
| val | thme | offset | 169 | 122 | 128 | 124 | False | False |
| val | thme | offset | 303 | 260 | 262 | 262 | False | True |
| val | thme | offset | 59 | 29 | 31 | 31 | False | True |
| val | thme | control | 237 | 88 | 88 | 90 | False | False |
| val | thme | control | 114 | 81 | 81 | 83 | False | False |
| val | tme | offset | 380 | 329 | 18 | 331 | False | False |
| val | tme | offset | 10 | 4 | 6 | 6 | False | True |
| test | tme | offset | 33 | 3 | 5 | 5 | False | True |
| val | tme | offset | 13 | 11 | 13 | 13 | False | True |
| val | tme | offset | 116 | 37 | 39 | 39 | False | True |
| test | tme | offset | 8 | 3 | 8 | 5 | False | False |
| val | tme | control | 17 | 15 | 15 | 17 | False | False |
| test | tme | control | 14 | 11 | 11 | 13 | False | False |
| val | lme | offset | 15 | 12 | 15 | 15 | False | True |
| val | lme | offset | 16 | 11 | 16 | 14 | False | False |
| val | lme | offset | 16 | 12 | 16 | 16 | False | True |
| test | lme | offset | 12 | 10 | 12 | 12 | False | True |
| val | lme | offset | 19 | 13 | 19 | 16 | False | False |
| val | lme | offset | 23 | 18 | 22 | 22 | False | True |
| val | lme | control | 25 | 18 | 18 | 22 | False | False |
| val | lme | control | 19 | 17 | 17 | 19 | False | False |

**判定：Lean 更常报在变异行上。** 支持「数据集 `line` 带偏移」的假象假说。
