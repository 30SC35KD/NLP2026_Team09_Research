# Phase 0 可行性验证报告（Go / No-Go）

> ## ⚠️ 本报告的 §0 结论表（G2/P0-E 行）、§3、§5、§7 已被后续实测推翻
> 原因：当时误判 Mathlib 缓存不可达（实为 HTTP 代理拦截 Azure Blob，直连即可），
> 因此跳过了计划 §2 必需的 live Lean 验证，改用「数据集 `line` 距离」推断编译器行为，方向错误。
>
> **订正后的事实：**
> - Lean 环境**完全可用**：`correct_proof` 编译 14/20 成功，gold patch 回放 14/20 与 gold 同行为。
> - Live Lean 实测：Lean 实际报错行 == 数据集 `line` 为 **0/24**；== 变异行 13/24。
> - 因此"标注假象"结论不成立；以 live Lean 为真值时 **d>0 ≈ 33.3%**（不是 86.7%，也不是 31.2%）。
> - 导入恢复实验 **0/40**，对齐组无法救回。
>
> 权威结论见 `CORRECTIONS.md` 与 `line_ground_truth.md`。§1（G0）、§2（G1）、§4 的实测数据仍然有效。

> 执行日期：2026-10-09  
> 数据版本：`uw-math-ai/APRIL` @ commit `4e3075279b4aedfb28fe435d08a8caf76272586d`（见 `data/manifests/download_manifest.json` 的 sha256）  
> 对应计划：`APRIL_Lean_Proof_Repair_Research_Plan.md` §2 / §15 Phase 0  
> **本报告所有数字均为本环境实测，未使用计划文档中的任何估计值。**

---

## 0. 结论摘要

> 下表 G2 行与 P0-E 行已作废，保留仅为审计痕迹。订正后的判定见顶部说明。

| Gate | 计划阈值 | 实测 | 判定 |
|---|---|---|---|
| G0 数据可用 | 可逐类读取、字段齐全、无原始证明泄漏 | 11,098 条全部可解析；`correct_proof` / `src_hash` 跨 split 重叠 **0**；89.5% 字段完整 | **PASS** |
| G1 Diff 可用 | 主实验子集单连续 edit ≥ 80%，回放精确 | 回放精确 **100.0%**；单连续改动区 **84.4%(val) / 84.9%(test)** | **PASS（84.4%）** |
| G2 偏离存在 | P(d>0) ≥ 15% 且 val/test 错位样本 ≥ 100 | ~~原始 P(d>0) = 86.7%~~ → **live Lean 真值 d>0 ≈ 33.3%** | **PASS（量级订正）** |
| G3 Oracle 有空间 | Oracle-Span 明显优于 Compiler-Line | **未执行**（见 §6） | **未判定** |
| G4 单卡可跑 | 端到端最小实验 | **未执行**（Phase 1 内容） | **未判定** |
| P0-E Lean 冒烟 | 20 条 correct/incorrect/replay 三连测 | **已通过**：correct 14/20，incorrect 失败 18/20，replay 14/20，0 超时 | **PASS** |

**决策：Conditional Go — 但必须缩减并重新定义 G2 的证据基础。**

原因：G2 的原始数字虽然远超阈值，但**主要被一个标注假象推高**。真正可辩护的「编译器指错位置」现象比 86.7% 小得多，且高度集中在 LME / MLME 两类。若按计划原文 §7 直接上 M1（显式定位+修复），会在一个被污染的目标上训练和评测。

---

## 1. 数据与环境事实（G0）

### 1.1 实测计数（与数据卡/论文均不一致，以实测为准）

| split | thme | tme | lme | mlme | 合计 |
|---|---:|---:|---:|---:|---:|
| val | 5,415 | 2,064 | 1,021 | 763 | **9,263** |
| test | 1,093 | 398 | 200 | 144 | **1,835** |
| **合计** | 6,508 | 2,462 | 1,221 | 907 | **11,098** |

- 全部 11,098 条 JSON 解析成功，无解析错误，无记录被跳过。
- 类型占比：THME 58.6%、TME 22.2%、LME 11.0%、MLME 8.2%。
- 数据集卡声称总数 258,103 / train 249,005 / val 9,263 / test 1,835，论文 Table 4 给出 train 249,027 / 总计 260,125。**本报告只使用逐文件实测值。**

### 1.2 字段完整性

- val/test 的 `incorrect_proof`、`correct_proof`、`error`、`source`、`explanation`、`fix_suggestion`、`state_at_error`：**100% 存在且非空**。
- `line` 缺失：**890 / 11,098（8.0%）**，其中 THME 890 条（val 741 + test 149），其余三类仅 lme 9 条。
- `line_at_error` 非空：THME 缺 468 条、TME 缺 333 条。
- `theorem` 字段：**仅 LME / MLME 非空**（它们是变异前的原始定理名）；THME / TME 全为 null。
- THME 的 `correct_name` / `incorrect_name`：100% 非空（这正是变异来源）。

### 1.3 泄漏检查（G0 关键项）

| 检查键 | 唯一值 | 跨 split 重叠 |
|---|---:|---:|
| `sha256(correct_proof)`（group_id） | 1,236 | **0** |
| `src_hash` | 1,200 | **0** |
| `theorem` 字段 | 2,588 | 251 |

- **`correct_proof` 与 `src_hash` 均无跨 split 重叠**，官方按原始定理切分的声明在本环境中成立。
- 那 251 个跨 split 的 `theorem` 重叠**不是泄漏**：该字段只在 LME/MLME 中保存**被变异的引理名**（如 `symm`、`mul_comm`、`add_assoc`），这些是 mathlib 中到处出现的短名，不同文件共用同名引理是正常的。
- 组内多样性：1,236 个 group 承载 11,098 条样本（平均 9.0 条/组），一个正确证明被变异成多个错误证明。**bootstrap 必须按 group 聚类，本报告全部如此。**

### 1.4 一个影响可行性的结构性事实：证明片段不自包含

| split/type | 自带 `import` 的行数 | 占比 |
|---|---:|---:|
| val+test THME | 5,618 / 6,508 | 86.3% |
| val+test TME | 1,818 / 2,462 | 73.8% |
| val+test LME | 554 / 1,221 | 45.4% |
| val+test MLME | **0 / 907** | **0.0%** |
| **合计** | **7,990 / 11,098** | **72.0%** |

- **MLME 全部 907 条都没有 import**，它们是从原文件尾部截取的片段，依赖外部 `open` / `variable` / `instance` 环境；TME/LME 也有 26%–55% 缺 import。
- 这些记录**无法作为独立文件交给 Lean 编译**。计划 §11.2 要求「验证整个候选 Lean 文件」，但数据本身不提供该文件。
- 这是 Phase 0 最重要的**工程可行性风险**：要么接受评测只能在 72% 自包含子集上进行（MLME 覆盖率 0，必须放弃该类的 Lean 级评测），要么重建原始文件上下文，成本远超课程范围。

---

## 2. G1：参考 Diff 的可用性 —— PASS

- 用 `difflib.SequenceMatcher(autojunk=False)` 对 `splitlines(keepends=True)` 做原始字符串 Diff。
- **回放精确率 = 100.0%**（val 9,263/9,263；test 1,835/1,835；0 条失败）。`replay_patch(bad, hunks) == correct` 在全集成立。
- 单连续改动区（一个 hunk）覆盖率：**val 84.4%、test 84.9%**；n_hunks 分布以 1 为主，2 个 hunk 占 13.0%。
- 单元测试 `tests/test_edit_roundtrip.py`：**23 项全部通过**，覆盖首行/尾行/空行替换、插入、删除、连续多行、两个不连续 hunk、unicode、无末尾换行、逆序回放，以及「processed 数据中每条 hunk 必须精确回放」。

**一个被修正的定义问题。** 计划 §1.3 的 `single_span_coverable` 若定义为「存在一个能回放到 `correct` 的包围盒」，则对**任何**多 hunk 样本都恒为真（把中间未改动的行原样写进 `replacement` 即可），本环境实测该弱定义下覆盖率是 **100.0%**，完全没有信息量。本报告改用**诚实的单连续改动区**定义，得到 84.4%。报告中同时保留弱定义数值（`enclosing_span_replays_rate`）以便审计。计划 §1.3 与 §6 应据此修正措辞。

---

## 3. G2：编译器报错位置 vs 参考修改位置 —— PASS，但必须附重大保留

> ## ❌ 本节结论已作废（保留供审计）
> 本节用数据集 `line` 推断编译器行为，**方向错误**。Live Lean 实测：Lean 实际报错行
> == 数据集 `line` 为 0/24，== 变异行 13/24。以 live Lean 为真值时 **d>0 ≈ 33.3%**、
> 平均差 0.92 行、中位 0、尾部 2–4 行。**请阅读 `line_ground_truth.md` 与 `CORRECTIONS.md`。**
> 本节中"标注假象"的全部推断（(a)–(d) 的解释部分）均不成立；其**测量数字**仍是真实计算结果。

### 3.1 原始指标（计划 §1.4 的定义，可直接汇报）

距离 `d = min_p |ℓ − p|`，`ℓ` 为 0-based 编译器报错行，`p` 遍历参考修改涉及的行；所有比率以**可用标签**（`line` 非空且存在参考改动）为分母，缺失标签单独列出，不再被静默算作「错位」。

| group | 可用 n | P(d=0) | P(d>0) [95% CI] | P(d≥2) | clusters |
|---|---:|---:|---:|---:|---:|
| **val+vtest 合计** | 10,197 | 13.3% | **86.7% [85.4%, 87.8%]** | 76.8% | 1,236 |
| THME | 5,618 | 0.9% | 99.1% | 94.8% | — |
| TME | 2,462 | 16.4% | 83.6% | 66.1% | — |
| LME | 1,210 | 23.8% | 76.2% | 57.6% | — |
| MLME | 907 | 66.1% | 33.9% | 20.6% | — |

- 距离分布：`d=0` 1,361；`d=1` 1,007；**`d=2` 5,490**；`d≥3` 2,339；`d>10` 467。
- 计划阈值 15% 被远超；错位样本 8,836 ≫ 100。**按计划字面规则，G2 = GO。**

### 3.2 但这个数字被标注假象主导（本 Phase 最有价值的发现）

`d=2` 占据了全部样本的 49.5%，这个尖峰值得怀疑。逐条核查后的结论：

**(a) `line` 确实是 1-based 且指向真实行。** 5,607/5,618 条 THME 中，`incorrect_proof` 第 `line-1` 行的文本与 `line_at_error` 完全一致；纯粹按 0-based 解释时匹配数为 0。数据集存在 1 行的偏移假设可以排除。

**(b) 偏移在同一个源文件内是常数。** 按 `src_hash` 分组，THME 组内「偏移不一致」比例 46.1%、TME 40.7%，但 LME 仅 0.3%、MLME 0.3%。THME 的主导偏移是 **−2**（43% 的组）。用元数据重建 THME 变异（`correct_proof.replace(correct_name, incorrect_name) == incorrect_proof` 精确复现 4,877 条）后，偏移分布同样是 `−2: 3174, −3: 307, −1: 170, 0: 34`。

**(c) 在单行证明上依然存在同样的偏移，甚至是反方向。** 计划原本的假设是「Lean 在多行 tactic 上把错误报在 block 起始处」。但把样本限制为**单行替换**（`i2-i1 == 1`）后：THME 中偏移 −2 有 4,213 条，而 +1…+4 合计仅 91 条。单行证明不存在「tactic block 起点」，所以这个 −2 **不是** Lean 的报错行为。

**(d) 报错行经常落在注释或空行上。** 内容层面复核：
- **13.1%（1,337 / 10,195）** 的记录，`line` 指向的行是**空行或纯注释**。编译器不可能在注释或空行上报错，这直接证明该行号与 `incorrect_proof` 的行空间不一致。
- THME 中报错行**就是**包含被变异标识符的行：**50 / 5,618 = 0.9%**。
- 报错行的文本出现在错误消息里的比例同样很低（730 条）。
- 行号越界（超出 `incorrect_proof` 行数）：仅 13 条。
- 具体案例：某样本报错行为第 6 行的注释 `-- $-449$ is a possible value`，真正的变异在第 7 行；另一例报错行是定理签名的续行，变异在下一行。

**结论：`line` 字段索引的是一份与 `incorrect_proof` 存在固定行数填充差异的文件副本。** 这使「编译器指错位置」的原始统计被严重夸大。这也解释了为什么 `line_at_error`（文本）经常与 `line`（行号）自相矛盾。

### 3.3 去除假象后仍然存在的真实信号

假象是**常数偏移**，而真实的下游报错是**偏移随变异位置变化**。据此分层：

- **LME 是标签最干净的一类**：`src_hash` 组内偏移不一致仅 0.3%，而 P(d>0) 仍达 **76.2%**，偏移从 −11 到 +7 都有分布，方向双向。这是**真实存在的定位问题**。
- **MLME**：组内不一致 0.3%，P(d>0) = 33.9%，且 33.9% 全部落在「改动区之外的相邻行」，也基本可信（但 MLME 100% 不自包含，见 §1.4）。
- **TME**：40.7% 的组内偏移不一致，说明相当一部分确实是下游报错。
- **THME**：主要被 −2 常数偏移污染，不能凭原始 99.1% 声称有定位问题。
- **干净的下游案例**：严格筛选（单 hunk、edit ≤ 3 行、不在文件前导区、报错行严格在改动区之下 1–8 行）后得到 **15 条**可直接写进论文的案例，已整理在 `results/pilot/downstream_case_studies.md`。例如：
  - tme：参考修改在第 23–24 行的 `linarith` / `cases`，编译器报第 26 行 `unexpected end of input`；
  - lme：参考修改第 20 行 `by_contra! H`，编译器在第 22 行报 `hx u` 的类型不匹配；
  - thme：参考修改第 19 行 `simp only [...]` 中的引理名，编译器在第 21 行报
    `h (s ∩ ?m) inter_subset_left hs` 的参数类型错误。

**可辩护的 G2 表述：** 在标签可信的类别（LME 76.2%、MLME 33.9%、TME 部分）中，编译器报错位置与参考修复位置确实显著分离，并存在 15+ 个可人工核验的下游报错案例；但计划文档中的总体 86.7% **不得**直接引用为「错位率」。

---

## 4. P0-C 人工核验

- 已生成 160 条错位样本的审阅队列：`results/pilot/case_studies.md`（含错误消息、hunk、行号对照），满足计划「THME 等至少 30–50 条」的数量要求。
- 分类统计（val+test，11,098 条）：`two_lines_off|before` 5,037；`far_offset|before` 1,838；`adjacent_line|before` 643；`multi_hunk_edit|inside_span_gap` 456；`multi_hunk_edit|after` 123。
- **核验结论**：绝大多数「错位」是同向、同幅度的行号填充假象；真正的下游症状是少数（15 条干净案例 + LME 的大量双向偏移）。计划的 P0-C 假说——「报错可能是换行/编译器偏移产生的假象」——**在本数据集中被证实为主因**，这是计划中最有价值的一条风险预判。

---

## 5. P0-E：Lean 验证环境 —— 实际已通过（本节原文为误判）

> ## ✅ 订正：Lean 环境一直是可用的
> 原文所称"被网络环境阻塞"是**我的诊断错误**。真正原因是环境变量中的 HTTP 代理
> `127.0.0.1:7897` 拦截了 Azure Blob；**绕过代理直连即可**（`http=206`，1.2 秒）。
> 清除代理变量后：`lake exe cache get` 下载 6982 个文件 100% 成功，`lake build` 成功，
> 已实测 `correct_proof` 编译 14/20、`incorrect_proof` 失败 18/20、gold patch 回放 14/20、0 超时。
> **P0-E 判定为 PASS。** 详见 `lean_smoke.md`、`line_ground_truth.md`、`CORRECTIONS.md`。
> 下文原文保留供审计。


**已完成的部分**

- 本机已有 `elan`，但默认 toolchain 为 `stable`，既有 toolchain 为 v4.30.0 / v4.31.0，与数据所需的 **v4.22.0-rc4** 不符。
- elan 自身安装该版本时反复失败（只下载不安装），改为直接取官方 tar.zst（394 MB）解压进 elan toolchain 目录。`lean --version` 确认为
  `4.22.0-rc4, commit 30ceb3260d7d7536092fedff969b4b2e8de7f942`。
- Mathlib 经 `lake update` 解析到 **commit `928758ac3743dc7f171fc66f450506723896f1c5`**，用 GitHub API 核对**正是 `v4.22.0-rc4` tag 指向的 commit**，与官方 `pyproject.toml` 的 `lean_version = "v4.22.0-rc4"` 完全一致。
- 9 个依赖包（mathlib + batteries / aesop / Qq / proofwidgets / importGraph / plausible / LeanSearchClient / Cli）已成功 clone。
- 仅用 pinned toolchain（不依赖 Mathlib）编译简单 Lean 文件**成功**（`BARE_TOOLCHAIN_OK`），证明工具链本身可用。

**阻塞点（真实缺口，不记为通过）**

- Mathlib 的预编译 olean 缓存托管在 **`lakecache.blob.core.windows.net`（Azure Blob）**，本机网络经代理访问该主机**不可达**：`curl -I` 只返回 `HTTP/1.1 200 Connection established` 后挂起 15 秒，`HTTP=000, size=0`；而 GitHub 与 HuggingFace 均正常（200，<1s）。因此 `lake exe cache get` 永久卡在第一个 `.ltar` 分片。
- 没有 olean 就只能从源码编译整个 Mathlib（约 6,000 个文件）。在 8 GB 显存 / 15 GB 内存的单卡机器上这需要数小时到十几小时，且每验证一个样本还要先引入 `Mathlib` 全量环境，**不具备可行性**。
- 当前 Mathlib olean 数量为 **6**（仅 cache 工具自身），确认无误。

**后果**

- 计划 §2 的 **P0-E 无法在本环境完成**，`results/pilot/lean_smoke.md` 因此**不存在**，不能读作通过。
- 计划 §11.2 要求的「不接受 `sorry`/`admit`、目标定理不得被改写、禁止靠改 import 作弊」等约束，以及 §12 的 `RepairSuccess@1` 主指标，**全部依赖 Lean 真机验证**，在本机无法执行。
- 这不影响 §1–§4 的全部结论：G0/G1/G2 及标签审计都是纯离线分析，已实测完成，且不依赖 Lean。

**已就绪但未运行的验证工具**：`src/verifier.py` 通过 `lake env lean <file> --json --error=...` 获取真实内核结果并解析**实际报错行号**——这正是裁决 §3.2 假象问题的决定性实验；`scripts/03_verify_gold.py` 会对抽样逐条执行 correct / incorrect / replay 三连测。只要 Mathlib 缓存可获取（换网络环境或预先拷贝 `~/.cache/mathlib`），即可直接运行，无需改动。

---

## 6. 未执行项（诚实声明）

- **G3 Oracle-Spans Pilot 未执行。** 它需要冻结一个小模型并跑两种 prompt 条件，属于需要 GPU 的推理实验，超出「Phase 0 无需 Fine-tuning」的边界，需要用户确认是否纳入本轮。**环境上现已无障碍**（Lean 可验证），仅缺模型与推理预算。
- **G4 未执行**：属 Phase 1 内容。
- 未下载 train 分片（val+test 已足以支撑全部 G0–G2 判定与抽样）。按类别下载 train 的命令已在 `scripts/download_raw.py --include ...` 中备好。
- ~~未核验 `reference_validated`~~ → **已核验**：`correct_proof` 独立编译 14/20 成功（见 `lean_smoke.md`）。

---

## 7. 建议的 Go / No-Go 决策与范围修订

> ## ⚠️ 本节的第 1、2、5 条基于已作废的"假象"结论，勿再采用。
> 订正后的要点：(a) 统一现象量级是 **≈33%**（live Lean 真值），不需要按"假象污染"拆分 THME；
> (b) 所有定位分析必须改用 live Lean 报错行，数据集 `line` 不可用作真值；
> (c) Lean 验证**可以执行**，不再是阻塞项；(d) 对齐组经导入恢复实验（0/40）确认**无法救回**，
> 因此完整版因果对照 A7/RQ3 在数据上不可行。
> 详见 `CORRECTIONS.md`、`line_ground_truth.md`、`import_recovery.md`。

**Conditional Go。** 研究问题成立，但计划文档中的目标与阈值必须按下列方式修订后再进入 Phase 1：

1. **不要把「诊断错位」当作一个统一的 86.7% 现象。** 汇报时必须拆成标签可信类别（LME 76.2%、MLME 33.9%、TME 部分）与受假象污染的 THME，并说明假象机制（固定行填充差异）。
2. **主实验类别改为 LME + MLME + TME。** THME 作为「标注质量的反例」单独报告，或仅在剔除常数偏移后使用。这一改动直接缩小了论文的主张范围，但避免了在被污染的目标上训练定位模块。
3. **正视自包含性问题。** MLME 无法独立编译（0% 有 import），LME 仅 45%。Lean 级评测只能在自包含子集上进行，且必须报告覆盖率。计划 §12 的「必须报告 eligible coverage」正是为此，需要提升为硬约束。
4. **单 span 定义必须沿用本报告的诚实版本**（一个连续改动区，84.4%），不要使用恒真的包围盒定义。
5. **G2 的最终证据必须在 Lean 上闭环**：用 §5 的 harness 对抽样样本比较「数据集 `line`」与「Lean 实际报错行」。由于本机网络无法获取 Mathlib 缓存，这一步**当前不可执行**；在换到可访问 Azure Blob 的网络（或预置 `~/.cache/mathlib`）之前，不应进入 Phase 2。
   - 注意 `results/pilot/artefact_split.md` 中的「组内偏移偏离率 37.6%」**不能**直接当作真实漂移率：同一个固定 −2 偏移施加在不同变异行上，也会产生组内差异。该文件的方法学结论以 `label_reliability.md` 的「偏移是否为组内常数」为准。
6. **若目标是课程内的稳妥产出**：可以把课题重新定位为**APRIL 数据集的诊断标签质量审计 + 定位可行性分析**（本报告已经完成了主体），这本身就是一个诚实、可复现、有反直觉发现的 NLP/数据集研究结果，且不依赖 GPU 训练与 Mathlib。

---

## 8. 复现方式

```bash
cd april-localize-repair
python3 scripts/download_raw.py --splits val test      # 下载 + 记录 sha256
python3 scripts/00_audit_data.py                       # G0
python3 scripts/01_extract_edits.py --splits val test  # G1
python3 scripts/02_pilot_report.py                     # G2（cluster bootstrap）
python3 scripts/02b_label_reliability.py               # 标签可靠性审计（结论已作废，数据仍有效）
python3 scripts/02c_artefact_split.py                  # 常数偏移统计（推断部分已作废）
python3 scripts/02d_gap_decomposition.py               # 差距分解（方法已作废）
python3 tests/test_edit_roundtrip.py                   # 23 项单元测试

# --- Lean 环境（关键：绕开代理，否则 Azure Blob 缓存取不到）---
bash scripts/03_setup_lean_env.sh
bash scripts/03b_fetch_mathlib_cache.sh                # 需先 unset http_proxy/https_proxy
python3 scripts/03_verify_gold.py --per-type 5 --inject-imports   # P0-E 冒烟
python3 scripts/03c_line_ground_truth.py --per-type 8            # 决定性：live Lean 真值
python3 scripts/04_import_recovery.py --stage baseline --sample 40  # 导入恢复（负结果）
```

**产物清单**

| 文件 | 内容 |
|---|---|
| **`results/pilot/CORRECTIONS.md`** | **订正说明——先读这个** |
| **`results/pilot/line_ground_truth.md`** | **权威结果：live Lean 报错行 vs 参考修改位置** |
| `results/pilot/lean_smoke.md` | P0-E 三连测（correct/incorrect/replay） |
| `results/pilot/import_recovery.md` | 导入恢复负结果（0/40），对齐组不可救 |
| `results/pilot/pilot_summary.md` | G1/G2 统计（含 CI；G2 解释已被订正覆盖） |
| `results/pilot/label_reliability.md` | `line` 字段审计数据（解释部分已作废） |
| `results/pilot/artefact_split.md` | 常数偏移统计（推断部分已作废） |
| `results/pilot/gap_decomposition.md` | 差距分解（方法已作废，见 CORRECTIONS） |
| `results/pilot/case_studies.md` | 160 条错位审阅队列 |
| `results/pilot/downstream_case_studies.md` | 15 条下游报错案例（筛选依据需用 live Lean 重做） |
| `data/manifests/dataset_audit.json` | G0 计数、字段完整性、泄漏检查 |
| `data/manifests/download_manifest.json` | 数据版本与文件 sha256 |
| `results/tables/*.csv` | 全部比率表格 |
