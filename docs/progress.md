# 平台与 Canvas 专题进度

> 当前项目状态以 [PROGRESS.md](../PROGRESS.md) 为准。本文件只保留平台与 Canvas 的当前实现、证据入口和未完成边界。
> 旧 RTL Canvas v3 阶段 0–4、平台整改阶段 0–11 的逐条日志已移出正文，可通过 Git 历史追溯。

## 当前实现

| 领域 | 状态 | 当前说明 |
|---|---|---|
| 同源部署与运行时配置 | 已实现 | `scripts/serve_web.py` 同源代理 `/api/v3`；`/v2` 与 `/v2/*` 在 `serve_web` 与 Vite 开发/预览入口均固定返回 **410 `V2_API_RETIRED`**，不再反代或回退 SPA；前端使用相对路径与 `/config.json` |
| 企业 API 与鉴权 | 部分完成 | `none` / `local_token` 已实现；`local_token` 支持 `/login`、只允许回环地址，并已通过真实浏览器登录与数据库活跃会话核验；真实 OIDC 仍受阻 |
| 独立 Worker 与原生判定 | 已实现 | 独立进程、Job / Attempt / fencing、`network=none`、原生 `results.xml` 计数与缺证据负例 |
| 存储、脱敏与资源限制 | 已实现 | MySQL 元数据、MinIO 字节、统一脱敏、CPU/内存/PID 限制与受管容器配额 |
| 设置中心 | 已实现 | 加密存储、个人/租户设置 API、主密钥启动检查与密钥轮换；生产密钥和 main profile 未验收 |
| 旧控制台入口 | 已迁移 | `/`、`/runs`、`/designs`、`/artifacts` 与旧 Canvas 路由统一迁移到 `/workspaces`；旧 Run 仅经显式 Scope 映射解析 |
| Workspace Canvas | 已实现 | Canvas 2D 编辑、Draft CAS、Task/Plan、Revision 选择、Run 历史与结果导航 |
| 统一 Design-to-EDA | 已完成 A–I | 固定 Revision 的 DAG、隔离执行、权威发布、回归与 Verification Task 收口 |
| 旧 v2 工作流 | 入口已退役、源码未删 | 阶段 0–3 完成；阶段 4a 已执行：`/v2` 在生产与 Vite 入口固定 410，`CDA_V2_UPSTREAM` 与 `/v2` 代理已拆除；阶段 4b「删除旧执行源码」**未发生**（2026-12-13 实测：`app/api/v2` 6 个 + `app/workflow/v2` 18 个文件仍在 HEAD、无删除提交，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」）；历史数据保留 |

## 当前验收入口

- 最近测试基线、容器治理、登录与存储恢复：[PROGRESS.md](../PROGRESS.md)。
- 本地开发者登录验收：[PROGRESS.md](../PROGRESS.md) §本地登录与存储恢复；错误密码负例截图：`artifacts/local-token-login-negative-check-fixed.png`。
- scratch 到期候选与首批清理：dry-run 773 个候选 / 590.08 MiB，1,113 个文本引用为 0、无持有租约；首批批准的 620 个 simulation 已删除，153 个未批准候选保留；结果在 `scratch/cleanup-apply-result.json`。
- 统一架构与 H 阶段真实验收：[unified-design-to-eda-acceptance.md](unified-design-to-eda-acceptance.md)。
- 旧 v2 退役阶段 0 汇总（实时迁移前）：`status=BLOCKED`、`phase0_status=PARTIAL_BLOCKED`；定向 23 passed，隔离归档导入与外部消费者确认 PASS，JSON 解析与 diff check PASS。证据 `scratch/v2-retirement-phase0-verification.json`，SHA-256 `0b0da2e1779e31aca021a9ba637ea027ca79ded4d15045f6a7ce0ce8b42b9b72`；该汇总早于实时 test 迁移。
- 旧 v2 退役阶段 0 实时 test 迁移：真实归档 `v2-20261125T062059Z-29d3a524` 已导入 live `cda_test` / `cda-artifacts-test`；`platform_runs` 18→19、`artifacts` 596→614、`platform_legacy_runs` 0→1、`platform_unified_history` 0→1、`platform_unified_checkpoints` 保持 0；v3 原生详情 / 报告 / 列表 / 固定版本下载 200，匿名 401，hidden、私有报告、ZIP、错误版本与不可见 scope 全部 fail closed。证据 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；未启用统一执行、未写 checkpoint、未改写历史字节。
- 旧 v2 退役阶段 0 实时 test 迁移前置：用户已批准实时 test 历史迁移；只读探测确认 `require_unified_scratch_name('cda_test', profile=TEST)` 实际返回退出码 1 并抛出 `CONFIGURATION_ERROR: 统一执行演练只允许专用 scratch 库`，scratch 正例退出码 0。已登记 `BLOCKER-013`；未绕过守卫、未执行 DDL、未写实时数据库或 MinIO。
- 旧 v2 退役阶段 0 仓库内消费者盘点：当前产品运行时导入图可达 65 个模块，活跃 `/v2` 字面量 0；独立 scratch 新鲜构建 `/v2` 路径命中 0，默认 Compose 仅有 `web`、`v3`。前端 73 文件 / 652 项、typecheck/build 与后端定向 15 passed。证据 `scratch/v2-retirement-phase0-consumers-confirm.json`，SHA-256 `c97bc555fad9a7b11a1c026540d1716a10b7efc9f262320220aa2dae3b0c1e23`；仓库外四项已由用户确认无旧依赖或已迁移，`BLOCKER-012` 已关闭。
- 旧 v2 退役阶段 0 本地真实归档：`v2-20261125T062059Z-29d3a524` 的 18 个 Artifact / 114,924 bytes 已导入随机 scratch；visible XML 7/0/0、hidden XML 3/0/0，统一 ledger 回填、v3 原生读取、公开/viewer 下载与私有证据拒绝均 PASS。证据 `scratch/v2-retirement-phase0-archive-import-c7575d5ec0bd/verification.json`，SHA-256 `8110ecc7f4c6d83538b50bd72dfb9de1efea210f0325194f2bfa50ac685922e4`；两个临时容器已精确清理，未写入实时库或实时桶。
- 旧 v2 退役阶段 4a（2026-12-01）：`/v2` 与 `/v2/*` 在 `serve_web` 与 Vite 入口固定 410；真实 8099 探测五个 GET 路径 + POST + HEAD 全 410 `V2_API_RETIRED`，`/api/v3/health` 200，`/` 200 HTML；构建产物 `/v2` 调用 0。证据 `scratch/v2-retirement-phase4a-verification.json`，SHA-256 `23a7dbf81392afdb3249603be97cfd684ac1d30cd782262ab9d381d67539abc2`；探测原文 `scratch/v2-retire-410-probe.txt`。
- `BLOCKER-014` 受控修复（2026-12-01）：两个篡改测试改为覆盖前保存权威字节、`finally` 写回，`_purge` 增删 `platform_design_files`；26 个历史坏对象复原、126 个孤儿索引行清理；修复后复跑两例仍不一致 0（索引 652→658、坏对象 0），孤儿索引 0，真实全量备份 PASS（1,316 对象、`verify_matches=true`）。证据 `scratch/tamper-object-repair-result.json`、`scratch/design-files-orphan-purge-result.json`、`scratch/design-files-orphan-probe.json`、备份目录 `scratch/backup-check-test-postfix-20261201T125114Z`。
- Verification Task / Workspace Canvas 证据：`artifacts/verification-task-34d34a1c9a2b/`。
- Canvas 架构与视觉约束：[canvas-architecture.md](canvas-architecture.md)、[design-tokens.md](design-tokens.md)。
- 部署与配置：[deployment.md](deployment.md)、[config.md](config.md)、[runbook.md](runbook.md)。
- 鉴权、隔离与脱敏边界：[security.md](security.md)。
- 历史截图与性能原始数据：`docs/screenshots/`、`docs/bench-phase2.json`、`docs/bench-phase4.json`。

## 未完成项与边界

- `BLOCKER-008`：离线环境缺 `PyJWT[crypto]`，真实 OIDC IdP 登录与依赖锁定未完成。
- 本机缺 `yosys`、`sby`、`z3`、`openroad`、`klayout`；相关阶段只能返回 `NOT_INSTALLED` / `SKIPPED_DEPENDENCY`。
- 生产部署仍需在目标环境验收 main profile 迁移、真实 IdP、独立 Worker、备份恢复与回滚。
- Compose 没有企业 Worker service；`local_token` 也不能用于监听 `0.0.0.0` 的 v3 容器。
- 旧 v2 退役阶段 0：独立随机 scratch MySQL/MinIO 中的统一 API → Worker → Docker → Cocotb → 原生 `results.xml` 链路真实 **PASS**（7/0/0），三个临时容器已精确清理；证据 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json`。
- 旧 v2 退役阶段 0 历史映射：实时 `cda_test` 原有 18 个历史 Run（9 PASSED / 9 BLOCKED）全部没有合法 `WorkflowReportV2` 报告，合格候选为 0；这些原 Run 保留不动、不作映射。实时统一 ledger 与映射样本改由合格真实归档导入完成，`BLOCKER-011` 已关闭；原始只读诊断见 `scratch/v2-retirement-phase0-history-candidates-verified.json`。
- 旧 v2 退役阶段 0 实时历史读取已可用：实时 test 统一 schema、归档导入与显式 Scope 映射 PASS；阶段 4a 已把 `/v2` 固定为 410 并拆除过渡代理，阶段 4b「删除旧执行源码」未发生（源码仍在 HEAD 中，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」），历史数据保留。
- 旧 v2 退役阶段 4b「删除旧执行源码」**未发生**（2026-12-13 实测更正）：`app/api/v2` 6 个源文件、`app/workflow/v2` 18 个源文件共 24 个文件仍被 HEAD 跟踪、工作树无修改，`git log --all --diff-filter=D` 查不到删除提交，`tests/` 下仍有 8 个文件 import 这两个包；原记录写的"7 个 / 16 个源文件与 17 个依赖旧链的测试文件已删除"与仓库不符，成因未定，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」。`app/tools/eda/bundle.py` 不得加入 `app/tools/eda/__init__.py` 的 `__all__`（指纹闭包约束，与源码是否删除无关）。
- WebGL Renderer 仍是 `UNSUPPORTED` 占位，当前固定使用 Canvas 2D。
- Canvas 已知边界：整网 AABB 命中、1600×900 双栏初始裁边、块描边对比度低于非文本 3:1 建议值；C1 只读综合结构图未实施。
- `@xyflow/react` 仍在依赖中但当前源码无引用；移除前需更新依赖与锁文件，并重跑 typecheck/test/build。
- 历史产物清理已形成 773 项 dry-run 候选与逐次审批建议，未删除用户数据、失败证据、旧表旧列、数据卷或远端唯一副本。

## 历史记录定位

```bash
# 查看本文件精简前的阶段日志
git log --follow --oneline -- docs/progress.md
git show <commit>:docs/progress.md

# 查看根 PROGRESS 精简前的 Phase 记录
git log --follow --oneline -- PROGRESS.md
git show <commit>:PROGRESS.md
```

旧阶段表中的“跳过 / 部分”只表示当时验收范围，不代表当前产品状态；后续统一 Design-to-EDA 与 Workspace Canvas 验收以上方当前入口为准，未消除的生产边界仍须保留。
