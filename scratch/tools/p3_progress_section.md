
## P3 遗留收口：两条深链用例、环境边界登记与 DP-1 口径重述（2026-12-13）

接《P3：Task / Workflow / Plan / Simulator 配置（2026-12-05）》自己写下的两条边界（`PROGRESS.md` 该节"边界"第 1、6 条）。
本轮**没有改任何产品代码**，只补测试与记录；`git diff --numstat` 复核 `web/src/pages/WorkspaceFlow.tsx` 仍是 21 insertions / 24 deletions
（与 P6 记账时一致，说明为验证用例敏感性临时注释掉的两条 `Route` 已原样恢复）。**未 commit**（HEAD 仍 `fbaffea`）。

### 一、闭合「两条新路由的 URL 直达未用真实路由表验证」

原边界描述：页面测试自带 `MemoryRouter` 命中真实路径，但只证明页面本身，证明不了 `WorkspaceFlow` 的路由表真的挂着这两条深链。

| 新增用例（`web/src/pages/WorkspaceFlow.test.tsx`） | 断言的真实内容 |
|---|---|
| `routes the verification workflow deep link onto the canvas with the task from the URL` | 用 `mount("/designs/<design>/tasks/<taskId>/workflow", …)` 走**真实 `WorkspaceFlow` 路由表**渲染出 2 个 `g.workflow-node`；请求里出现 `…/tasks/<taskId>/workflow/draft` 与 `…/workflow/capabilities`（`:taskId` 确实从 URL 透传到服务端路径）；节点库只列服务端 `capabilities` 返回的种类 |
| `routes the task preflight deep link onto the preflight page without creating a run` | 深链进预检页显示 `No preflight executed yet in this view`；只读地拿 `…/tasks/<taskId>/binding` 与 `…/plan-versions/<id>/full-input`；**没有任何 `verification-previews` 请求、没有任何非 GET 方法**（`verificationReader()` 对非 GET 直接 `throw`，写请求会让用例当场失败） |

夹具上顺手把该文件本地的 `json(body, status)` 扩成 `json(body, status, headers)`（页面级夹具需要 `ETag` 头；默认行为不变，其余 28 条用例未受影响）。

**用例敏感性证明**（不是恒绿）：临时把 `WorkspaceFlow.tsx` 里那两条 `Route` 注释掉后 `npx vitest run src/pages/WorkspaceFlow.test.tsx -t "deep link"`
→ **2 failed | 28 skipped**（`expected  to have a length of 2 but got +0` 与预检页文案找不到），恢复路由后同文件 **30 passed**。日志：`scratch/tools/p3_deep_link_negative.log`。

**本轮真实门禁输出**（Windows 侧 `web/`）：

| 命令 | 结果 |
|---|---|
| `npm run test` | **83 files / 865 tests passed**，51.33s，exit 0（`scratch/tools/p3_web_test_final2.log`） |
| `npx vitest run src/pages/WorkspaceFlow.test.tsx` | **30 passed**，4.52s |
| `npm run typecheck` | **exit 0**，`error TS` 计数 0（`scratch/tools/p3_web_typecheck.log`） |
| `npm run build` | **exit 0**，`built in 751ms`（`scratch/tools/p3_web_build.log`） |

失败留痕（不删）：首版把请求 URL 快照写在 `findByText` 之后立刻断言，全量并发跑时 `full-input` 还没发出去 → **1 failed | 864 passed**
（`scratch/tools/p3_web_test_final.log`，`AssertionError: expected […] to include '…/plan-versions/…/full-input'`）。
这是我测试代码的竞态，不是产品缺陷；改成 `waitFor` 轮询请求列表后连续两轮全量绿。**没有**为此放宽任何产品断言，也没有把该用例标 skip。

### 二、闭合「该环境边界当时写不进 `BLOCKERS.md`」

`PROGRESS.md:360` 记录：全量 `tests/integration -m storage_docker` 同进程串行建/拆 21 个隔离 MySQL 会把 60 秒就绪窗口压穿
（首跑 24 个 `INFRA_FAULT` + 2 个连带失败），本应立为 BLOCKER，但当时该文件处于 IDE 待审改动状态、写入被工具拒绝，只留在 PROGRESS 里。

本轮把它正式登记为 **`BLOCKERS.md` 的 BLOCKER-016**（`BLOCKER-015` 编号已被"计划 P5 外部验收门禁"占用，取下一个空闲编号），
内容含现象、定界证据（五片分片真实计数 + 失败文件单跑 1 passed）、根因观测、绕行、明确禁止事项与解除条件；
并在 `PROGRESS.md:360` 原句后面加了一句 2026-12-13 更正指向该编号，**当时的记录原文一字未改**。
事实核对：`tests/support/unified_mysql.py:92` 确为 `for _ in range(60)` + `sleep(1)`，抛 `InfrastructureFault("隔离 MySQL 容器在 60 秒内未就绪")`；
`scratch/p3_it_shards.sh`、`scratch/p3_it_shards.out`、`out/it-b3-rerun.txt` 三个证据文件都还在。**本轮没有重跑全量集成，也没有放宽那 60 秒。**

### 三、按 DP-1 重述：P3 剩下"没做"的三项，逐项说明为什么不是实现缺口

`docs/decisions.md` DP-1 是既有决策，本轮按它重述而非推翻：

| 项 | DP-1 口径 | 本轮处置 |
|---|---|---|
| 统一执行器原生 DAG 失败回环（`on_success/on_failure/on_terminal` 运行期分支） | 控制边在**画布图编译期**校验（P3 已做：`control_edge_duplicate` / `control_edge_unknown_node` / `control_trigger_unsupported` 等 14 个诊断码）；运行期用「失败仿真 → Debug 提案 → 审批 → 子 Run 重验」的子 Run 链表达；`published.py` 对 `ORCHESTRATION_KINDS` 的编译期 `ConflictError` 是**正确边界**，不得为"让 DAG 跑通"删掉或放宽，也不得给统一 `StageState` 塞 `WAITING_APPROVAL` 伪装调度完成 | **不实现**。任务书（`AGENTS.md` 分阶段表 + `docs/plan-extended-phases.md` Phase 8–12）里没有"原生 DAG 回环调度"这一项；DP-1 说它属"计划 P6+ 独立设计，须单独论证"，即先有新的决策记录并重定义 workflow hash 口径、Manifest 收单条件与全部相关回归，才谈得上实施。本轮把它从"P3 未完成"重述为**非目标**，避免后续会话误当缺陷去改 `published.py` |
| 商业仿真器（questa / vcs / xcelium）真实执行 | 批准目录里只有 verilator、icarus 本地可执行配方，其余恒判 `local_execution_unavailable`；预检对商业许可证不推断，没探测就是 `unknown` | **External Dependency**：P4 已按现场探测把对应门禁判 **BLOCKED**（既非通过也非失败）。缺许可证与安装现场，不在 P3/P6 用假数据补 |
| `unified_14/15` 接生产库 | P3 只落表与服务，数据库测试一律用一次性 MySQL/MinIO | **属 P7 生产装配**，且实时写入需要迁移授权；本轮未触碰任何生产/日常库 |

### 四、P3 退出状态（诚实口径）

- 《P3》节自己列的 6 条边界，本轮关掉 2 条（第 1 条深链用例、第 6 条 BLOCKERS 登记欠账），第 3、4、5 条按上表重述为外部依赖 / 预期口径，第 2 条（`claim/lease/fence/typed receipts` 属 `unified_16`）已由 P4 承接。
- 因此 **P3 不再有余留的实现缺口**，但**不等于 P3 已整体验收通过**：`config/ide_acceptance.json` 里相关 requirement ID 要翻 `passed`
  仍需 automated + integration 双证据逐项对齐，本节只是补上它欠的证据与记录。
- 本轮改动面：`web/src/pages/WorkspaceFlow.test.tsx`（新增 2 条用例 + 1 个只读回答函数与若干夹具，约 105 行）、`BLOCKERS.md`（+18 行 BLOCKER-016）、
  `PROGRESS.md`（P3 第 6 条加更正、本节）；`app/`、`scripts/`、其余 `web/src` 产品代码零改动。
- 未 commit；P6 那一节的残留边界（口令登录、账本翻牌、隔离栈回收）仍然成立，未被本节宣称解除。
