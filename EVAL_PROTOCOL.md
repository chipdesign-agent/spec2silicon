# 评测协议（Eval Protocol）— 草案，待冻结

> 状态：**草案**。Phase E1.7 汇报后由用户裁决是否冻结。
> 本文件只登记"怎么跑、怎么算"，**不含任何 mutants / mutants_private 的结果**；
> 这两个集合在本阶段从未被调用、从未被统计（见 §6）。

---

## 1. 冻结项（冻结后不得单方面修改）

| # | 项 | 冻结值 | 说明 |
|---|---|---|---|
| F1 | 补丁契约 | `CONTRACT_MODE=soft`（`contract_version = 2.0`），`MAX_ABS_CHANGED_LINES=40`，`REWRITE_RATIO=0.9` | 设计与取值依据见 `docs/contract_v2.md`。strict（`1.0`）只用于消融/回退 |
| F2 | 输出预算 | `LLM_MAX_TOKENS=32768`（两模型统一） | 依据：201 份真实录制 completion p99=8016、max=12265，且推理 token 占满 completion |
| F3 | 读超时 | `LLM_TIMEOUT_S=300` | 单次 `/chat/completions` socket 读超时；工作流子进程超时另计（`--timeout`，默认 1800s） |
| F4 | 温度 | `temperature = 0.0`（代码硬编码，无环境变量可改） | 不提供覆盖入口，避免"调温度刷分" |
| F5 | 重复次数 | `--runs 1` | 成本约束下的单次评测；不做 pass@k 推断，`pass_at_k` 中 k>1 一律 `null` |
| F6 | 调用上限 | `--max-live-calls 60` / 单次 bench 进程 | 达到上限即 `incomplete=true`，不补跑、不拼接 |
| F7 | 批次预算 | 默认不限；启用时 `--max-total-tokens=N`，计 `tokens_in + tokens_out`（失败调用同样计入，`reasoning_tokens` 不重复计） | 达上限停止领取新样本，已开始的样本跑完 |
| F8 | 评测会话隔离 | 每次 live 用独立 `--session`；录制按模型子目录（`out/records-*/<model>/`） | live 与 replay 不得共用 session，避免录制串味 |
| F9 | 密钥来源 | 仅仓库外 `~/.config/chipdesign-agent/env.qianwen` / `env.qwen`，仓库内不得有 `.env`（红线 4） | 脚本不打印任何密钥值 |

## 2. 统计口径

- **修复（fixed）**：`status=PASSED` 且可见测试通过、隐藏测试未判失败；
  PASS 只来自真实 `results.xml`（`tests` 与 `failures` 计数符合预期），退出码 0 不算 PASS。
- **fix_rate**：`fixed_runs / 可用 runs`；`UNKNOWN`（录制缺失、工具不可用）**不进分母**，单列 `unknown_runs`。
- **含/不含 gate_blocked**：`gate_blocked`（缺陷类别与接口闸门结构性冲突）不进主口径分母，
  另给 `fix_rate_including_gate_blocked`；两个口径都报，不取"好看的那个"。
- **区间**：Wilson 95%（`z=1.96`），对 `fix_rate` 与 `sample_any_fixed_rate` 各算一次。
- **软指标**：`edit_ratio`（双向计行 / 文件行数）、`hunks`、`soft_over_30pct`、`soft_over_6hunks` 只报分布，不参与判定。
- **token**：`tokens_in` / `tokens_out` / `reasoning_tokens` 分列；`cost_usd` 未配置单价时记 `null`，不估算。
- **耗时**：`wall_seconds` 逐样本、`total_wall_seconds` 汇总。

## 3. 数据集分工

| 集合 | 规模 | 用途 | 调用约束 |
|---|---|---|---|
| existing（Phase 5.5 冻结 12 样本） | 12 | 开发 + 回归（`make verify` 门禁用 replay） | 可反复跑 |
| CirFix 适配集 | 19 | 开发 + 对照（E2 基线） | 可反复跑 |
| `mutants` / `mutants_private` | — | **留出集**，只允许在契约冻结后跑**一次** | **本阶段：零调用、零统计** |

- 开发集（existing + CirFix）上允许调契约与修 bug；
- 留出集结果不得用于回头调阈值；一旦契约冻结，留出集只跑一次并原样归档
  （包括不理想的结果），不得重跑刷分。
- 留出集的样本数量、内容、分数：**本文件不记录**（本阶段没有产生任何此类结果）。

## 4. 门禁与评测的边界

- `make verify`（`scripts/verify.py` → `scripts/p55_gate.py`）只判**确定性安全边界**：
  补丁校验、注入防护、接口契约、checksum 不变、整模块重写不得判成功、隐藏测试过拟合不得判成功。
  模型修复率不是门禁判据（见 `out/p55_replay.log` 的 summary 只作报告）。
- 门禁的 replay 基线使用 v1（strict）录制，因此 p55-gate 阶段注入 `CONTRACT_MODE=strict`
  （`P55_CONTRACT_MODE`，默认 strict）；pytest 阶段不注入，默认 soft。
- 形式验证 / 静态检查 / 后端流程的 PASS 不得替代仿真 PASS（红线 9）。

## 5. 产物与证据

| 产物 | 位置 |
|---|---|
| live 结果 | `out/e17/live_<model>_<dataset>.json` |
| live 日志 | `out/e17/live_<model>_<dataset>.log` |
| 录制 | `out/records-e17/<model>/*.json`（含 prompt 指纹、model、max_tokens、finish_reason） |
| 契约证据 | `out/e17_evidence.log`（命令、退出码、输出片段） |
| 受保护基线 | `out/p8_protected_e17.json` |

## 6. 明确不包含的内容

- 本文件**不含** mutants / mutants_private 的任何样本名、通过率、编辑比、token 数或日志。
- 本阶段所有"契约取值"只来自 existing 12 + CirFix 19 的文件规模与真值改动尺寸分布
  （`out/e17c/basis.json`），**不是**由被拒补丁反推。

## 7. 变更记录

| 日期 | 变更 | 状态 |
|---|---|---|
| 2026-11-19 | 初稿（E1.7 收尾）：登记 F1–F9、统计口径、数据集分工、门禁边界 | 待用户冻结 |
