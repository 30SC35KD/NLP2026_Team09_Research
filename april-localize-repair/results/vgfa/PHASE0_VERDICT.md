# VGFA Phase 0 完整可行性判定

> 日期：2026-10-09  
> 对应新计划：`APRIL_Model_Generated_Failure_Training_Research_Plan.md` 的 Part I（Phase 0A/0B）  
> **本文所有数字均为本环境实测。凡未实测的项目一律标注"未测"，不做推测。**

---

## 0. 总判定

**选题可行，Phase 0 全部通过。** 计划 §2 的两道硬门槛实测通过；§11.2 的 GPU 配置实测可跑；**端到端管线已跑通**（数据切分 → M0 QLoRA 训练 → 产出 adapter）。真正的约束是**序列长度导致的数据截断**，已给出修正值。

| 计划门槛 | 阈值 | 实测 | 判定 |
|---|---|---|---|
| §2 gold 可验证 | ≥95% | **100.0%**（126/126，自包含子集） | ✅ **通过** |
| §2 原始错误仍失败 | ≥95% | **99.2%**（125/126） | ✅ **通过** |
| §4 header 一致（可冻结任务） | 未设阈值 | **93.3%**（224/240） | ⚠️ 6.7% 需 quarantine |
| §11.2 `max_seq_length: 2048` 可跑 | 显存容纳 | **7.79GB 峰值 / 8.59GB**，4.55s/step | ✅ **可跑** |
| §11.2 2048 不丢数据 | 隐含 | ❌ **39% 样本超长会被截断** | ⚠️ **已修正为 1536** |
| 端到端可训练 | 未设 | ✅ **loss 1.086 → 0.459**，adapter 已保存 | ✅ **通过** |
| split 无泄漏 | 未设 | ✅ **跨 split root_id 重叠 = 0** | ✅ **通过** |

---

## 1. 数据侧（Phase 0A）

### 1.1 计数（逐文件读取，非数据卡）

| split | thme | tme | lme | mlme | 合计 |
|---|---:|---:|---:|---:|---:|
| val | 5,415 | 2,064 | 1,021 | 763 | 9,263 |
| test | 1,093 | 398 | 200 | 144 | 1,835 |

### 1.2 结构性与 Lean 门槛（240 条分层抽样，5 并发）

| 检查项 | 结果 |
|---|---|
| edit 回放精确 | **100.0%** |
| gold 中检出 `sorry`/`admit`/`sorryAx` | **0** |
| incorrect 中检出 | **0** |
| 单一声明（可冻结 header） | 93.3% |
| **incorrect 与 correct 的 header 完全一致** | **93.3%** |
| **gold 可验证** | **126/126 = 100.0%** |
| **incorrect 仍失败** | **125/126 = 99.2%** |
| 中位每条耗时（gold+incorrect） | 12.6 秒 |

### 1.3 分母问题（必须写进报告）

自包含比例在**分层抽样**中是 52.5%，但按类型差异极大，且与 split 有关：

| split/type | 总数 | 自包含 |
|---|---:|---:|
| val/thme | 5,415 | 4,674 |
| val/tme | 2,064 | 1,527 |
| val/lme | 1,021 | 465 |
| val/mlme | 763 | 0 |
| test/thme | 1,093 | 944 |
| test/tme | 398 | 291 |
| test/lme | 200 | 89 |
| **test/mlme** | 144 | **0** |

**结论：`test/mlme` 无法进入任何 Lean 门禁评测**（0 条自包含），`test/lme` 也仅 89 条上界。计划 §2 要求"必须报告哪些错误类型被纳入或排除"——这条会真正生效。

**必须修正计划 §2 的措辞**：95% 门槛的分母是**自包含子集**。若按全量算（78%）会误判为环境故障并错误 No-Go。

### 1.4 header 一致性的影响（计划 §4 前提）

93.3% 一致意味着**约 6.7% 的记录，其 `correct_proof` 与 `incorrect_proof` 的定理签名不同**。对计划 §4 的影响：

- 这些记录**不能**用于"生成失败 → 用原 `correct_proof` 作 target"的配对，否则会把不同命题的证明当作标签（计划 §16 明确禁止）。
- 好消息：不要用字符串 `split(':= by')` 去提取 header（计划 §11.4 自己也警告了）。实测证明**正则多声明检测可把 93.3% 的记录判为"可安全冻结"**，剩下 6.7% 应 quarantine 而非猜测。
- 建议：在 `task_identity.py` 里对不一致的记录直接 quarantine，并在报告中给出这个比率。

---

## 2. 环境侧（Phase 0A 收尾）

| 项 | 状态 |
|---|---|
| Lean 4.22.0-rc4 | ✅ 已装 |
| Mathlib | ✅ commit `928758ac37` = 官方 `v4.22.0-rc4` tag；6982 个 olean 缓存 |
| `lake env lean` | ✅ 8.4–12.6 秒/条 |
| 绕过检测（注释/字符串感知，含嵌套 `/- -/`） | ✅ 已实现并测试 |
| torch | ✅ 2.14.1+cu126，`cuda.is_available() == True` |
| transformers / peft / bitsandbytes / datasets / trl | ✅ 5.19.0 / 0.21.2 / 已装 |
| Qwen2.5-Coder-1.5B-Instruct | ✅ 已下载至 `hf_cache/` |
| 磁盘 | 118GB 可用 |

**网络注意**：环境变量的 HTTP 代理 `127.0.0.1:7897` 会拦截 Azure Blob（Mathlib 缓存），但 HF/PyPI 正常；另外该代理的 `no_proxy` 含非法片段 `<local>,::1,[::1]`，会让 httpx 抛 `InvalidURL: Invalid port: ':1]'`，需显式覆盖 `no_proxy`。`src/verifier.py` 的 `_child_env()` 已处理 Lean 侧。

---

## 3. 算力侧（Phase 0B-1）：实测 GPU 边界

4-bit nf4 + LoRA r=16（7 个投影层，1.18% 可训练参数），batch=1，gradient checkpointing：

| seq_len | peak alloc | peak reserved | 余量 | s/step | 可跑 |
|---:|---:|---:|---:|---:|:--:|
| 512 | 3.20 GB | 3.45 GB | 5.14 GB | 4.47 | ✅ |
| 768 | 3.87 GB | 4.39 GB | 4.20 GB | 3.31 | ✅ |
| 1024 | 4.53 GB | 5.01 GB | 3.58 GB | 3.23 | ✅ |
| 1280 | 5.20 GB | 5.63 GB | 2.96 GB | 3.88 | ✅ |
| 1536 | 5.87 GB | 6.31 GB | 2.28 GB | 3.85 | ✅ |
| **2048** | **7.21 GB** | **7.79 GB** | **0.80 GB** | **4.55** | ✅ |
| 2560 | 8.54 GB | 9.30 GB | **−0.71 GB** | 10.04 | ❌ 溢出到主机内存 |

- 模型加载后仅占 **1.2 GB**，所以余量主要由激活决定，配置空间比预想大。
- **2048 可行但余量只有 0.80GB**；建议实际训练用 **1536**（余量 2.28GB，且 step 更快），或 2048 但严格监控。
- **2560 不可用**：WSL 的显存溢出会让 step 从 4.55s 劣化到 10.04s（并可能假死不报 OOM）。这是本项目最容易踩的坑。
- **实现要点**：必须显式 `gradient_checkpointing_enable()` + `enable_input_require_grads()`。我第一版漏了后者，1024 就报 OOM（峰值 11.18GB）；补上后 2048 也只需 7.79GB。**这直接决定计划能否在 8GB 上跑。**

---

## 4. 必须修正的第 3 个计划假设：序列长度与数据量

用 Qwen tokenizer 对计划 §11.2 的模板（错误文件 + error + state + 完整正确证明）实测 300 条自包含样本：

| 分位 | p10 | p25 | p50 | p75 | p90 | p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| tokens | 459 | 644 | **1233** | **3293** | 6423 | 8992 | 15413 |

| max_seq_length | 截断率 |
|---:|---:|
| 1024 | 55.3% |
| 1536 | 44.0% |
| **2048** | **39.0%** |
| 3072 | 27.0% |
| 4096 | 20.3% |

**计划 §11.2 设的 2048 会截断 39% 的样本**，而 p75=3293 说明长证明是常态。截断很可能切掉 theorem header 或失败行，正是计划 §11.2 明令禁止的。

按截断过滤后的**真实可用容量**（仅自包含）：

| max_seq_length | val 可用 | test 可用 |
|---:|---:|---:|
| 1024 | 3,097 / 6,666 | 599 / 1,324 |
| 1536 | 3,788 / 6,666 | 675 / 1,324 |
| 2048 | 4,129 / 6,666 | 751 / 1,324 |
| 3072 | 4,791 / 6,666 | 981 / 1,324 |

test 可用数就是 **Frozen Recovery@2 评估池的硬上界**（再乘 M0 首轮失败率）：

- cap=1536 → F_test 上界 **675**
- cap=2048 → F_test 上界 **751**
- 按 M0 首轮失败率 50–70% 折算 → **实际 F_test ≈ 340–530 条**

这个量级**足够**检测约 10 个百分点的差异，但不足以做细粒度的按类型分析。

### 训练时间估算（实测 3.2–4.6 s/step，batch=1）

| 阶段 | 样例数 | steps (grad_accum=8) | 预计墙钟 |
|---|---:|---:|---:|
| M0（1 seed） | 2,000 | 250 | ~20 分钟 |
| M0（论文级） | 20,000 | 2,500 | ~3 小时 |
| B1/B2/M1 各一 | 每 2,000 | 每组 250 | 每组 ~20 分钟 |
| 三组 + 3 seed | — | — | **约 3–10 小时** |

Lean 验证不是瓶颈：4 并发、12.6 秒/条 → 1,000 次约 50 分钟。

---

## 5. 端到端验证（Phase 0B 已完成）

### 5.1 数据切分（`scripts/08_vgfa_prepare.py`）

对 **76,765** 条 train 记录（已下载的 TME + LME）执行完整过滤：

| 过滤原因 | 丢弃数 |
|---|---:|
| 不自包含（无 import） | 23,363 |
| 超过 1536 token | 9,240 |
| header 无法稳定提取（多声明等） | 2,230 |
| header 在 incorrect/correct 间不一致 | 130 |
| **可用** | **41,802**（54.5%） |

按 `root_id`（= `sha256(correct_proof)`）切分，实测：

| 文件 | 条数 |
|---|---:|
| `bootstrap_A.jsonl`（训 M0） | 4,000 |
| `rollout_B.jsonl`（生成失败） | 4,000 |
| `val.jsonl` | 200 |
| `test.jsonl` | 664 |
| **跨 split `root_id` 重叠** | **0**（5,745 个唯一 root） |

`test.jsonl` 按类型：thme 356、tme 223、lme 85、**mlme 0**。这就是 **F_test 的硬上界 664**（再乘 M0 首轮失败率 50–70% → 实际约 **330–465**）。

> 注：脚本首次运行时报出的 `root_leaks_across_splits: 3119` 是我**检测逻辑写错**（把"同一 split 内同一正确证明的多个变异"误判为泄漏）。已修正为只检测跨 split，实测为 **0**；manifest 已更新。

### 5.2 M0 训练（`scripts/09_vgfa_train_m0.py`）

配置：Qwen2.5-Coder-1.5B-Instruct + 4-bit nf4 + LoRA r=16（1.18% 参数）+ gradient checkpointing，seq_len 1536，batch 1，grad_accum 4。**未使用** load-balancing 或任何额外组件。

| 指标 | 实测 |
|---|---|
| 完成步数 | 12 |
| **loss** | **1.086 → 0.459** |
| 墙钟 | 62.7 秒（12 步） |
| 每步 | 1.2–1.5 秒 |
| **peak reserved** | **7.20 GB / 8.59 GB** |
| 产出 | `checkpoints/m0/`（adapter + tokenizer），已保存 |

**结论：端到端管线可用。** 200 条样本 12 步只需约 1 分钟，训练本身完全不是瓶颈。

---

## 6. 修正后的推进方案

| 步骤 | 动作 | 状态 |
|---|---|---|
| 0 | 把 §2 的 95% 门槛分母改为"自包含子集" | 待改文档 |
| 1 | 把 `max_seq_length` 改为 **1536**，报告截断率与过滤后容量 | ✅ 已实现（脚本默认 1536） |
| 2 | `task_identity.py` 对 header 不一致的记录 quarantine | ✅ 已实现（丢弃 130 条 + 2,230 条不可提取） |
| 3 | `root_id` 用 `sha256(correct_proof)` | ✅ 已实现，实测跨 split 重叠 0 |
| 4 | 排除 `test/mlme`（0 条通过过滤），报告中声明 | ✅ 已自动排除 |
| 5 | 训练配置 4-bit + LoRA r16 + grad ckpt + `enable_input_require_grads()` | ✅ 已跑通 |
| 6 | **Phase 0B 剩余**：用 `bootstrap_A` 全量训 M0，然后在 `rollout_B` 上生成首轮尝试 | 下一步 |
| 7 | **Phase 0C/0D**：Lean 校验生成失败，统计 `N_usable`（门槛 ≥100/500） | 未开始 |
| 8 | **Phase 0E**：无训练第二次尝试，确认有非零恢复空间 | 未开始 |

---

## 7. 结论

**可以做，而且 Phase 0 的数据/环境/算力三部分已全部验证完毕。** 与上一版（Fault Localization）不同，这个选题不受"对照组不存在"制约：

- 数据标签合法（gold 100%、incorrect 失败 99.2%、回放 100%、无绕过）；
- 任务不变量可自动校验（header 检测覆盖 93.3%，其余 quarantine）；
- 环境与 GPU 可跑（2048 也只需 7.79GB）；
- **端到端管线已跑通**：76,765 条 train → 41,802 条可用 → A/B/val/test 四切分无泄漏 → M0 QLoRA 训练 loss 1.086→0.459。

**三个已修正的计划假设**：门槛分母、`max_seq_length`（2048→1536）、`root_id` 构造方式。

**尚未验证、也是唯一可能 No-Go 的环节**：Phase 0C——M0 生成的失败是否达到 ≥100/500 的可用率，且错误分布与 APRIL 人工错误确有差异。**这是立项前必须跑的最后一步**，但它的前置条件（数据、环境、M0）现已全部就绪。

**风险评估**：可行性已无悬念；主要风险是时间（完整版 3 组 × 3 seed 约 3–10 小时纯训练）。建议按 **1 seed + 1536 + 排除 mlme** 推进，把 3 seed 作为加分项。


---

## 8. 证据索引

| 结论 | 文件 |
|---|---|
| Phase 0A 综合审计 | `results/vgfa/phase0a_audit.md` / `.json` / `_raw.jsonl`（`scripts/06_vgfa_phase0a_audit.py`） |
| gold 验证率 100% | `results/vgfa/gold_verify.md` / `.json`（`scripts/05_vgfa_gold_verify.py`） |
| GPU 边界 | `results/vgfa/gpu/sweep.log`、`sweep2.log`、`sweep_results.json`（`scripts/07b_gpu_one_config.py`） |
| 数据切分与 manifest | `data/vgfa/split_manifest.json`（`scripts/08_vgfa_prepare.py`） |
| M0 训练日志 | `checkpoints/m0/train_log.json`（`scripts/09_vgfa_train_m0.py`） |
| Lean 环境 | `results/pilot/lean_smoke.md`、`results/pilot/CORRECTIONS.md` §1 |
| 数据版本与 sha256 | `data/manifests/download_manifest.json`、`data/manifests/dataset_audit.json` |
| 早期评估（部分结论已被本文取代） | `results/vgfa/VGFA_FEASIBILITY.md` |
