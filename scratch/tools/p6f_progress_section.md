
## P6 服务端驱动续页与实机验收：All Runs / 持久通知 / 报告子资源（2026-12-13）

接续《P6 前端接线：报告索引改由服务端驱动》里明写的两条边界——"子资源 UI 未接"与"未做实机浏览器验收"。
本轮把剩下的两个跨 Run 读取面改成服务端驱动、补上报告子资源 UI，并在真实隔离实例（MySQL + MinIO + 受管容器）
上完成服务端 HTTP 取证与真实浏览器走查。**全程未 commit**（HEAD 仍为 `fbaffea`）。

### 一、All Runs 索引：服务端过滤 + 签名游标翻页（P6-b）

| 文件 | 真实改动 |
|---|---|
| `app/workflow/unified/runs.py`（+78 行） | 新增 `LogicalRunStore.page()`：以 `(created_at, run_id)` 二元组为键的数据库内键集分页，下一页取"严格早于该二元组"；总数来自同过滤条件的 `COUNT(*)`，与页内条数无关 |
| `app/api/v3/unified_runs.py`（+90 行） | `GET …/runs` 的响应由裸数组改为分页信封 `RunPageView`（`items / next_cursor / has_more / count / total / filters / complete`），过滤参数补齐 `design_id` / `states` / `workflow_id` / `q` / `order` / `limit` / `cursor` |
| `web/src/api/workspace.ts`（+331 行） | Run 索引、通知流与报告子资源的类型与请求方法全部按服务端契约拼装（多值 `states`、`cursor` 只透传不解读） |
| `web/src/components/design/DesignRunsPanel.tsx`（+15）、`web/src/pages/DesignRunsPage.tsx`（+68/−… ）、`web/src/pages/WorkspaceFlow.tsx`（+45） | 设计级 Runs 与 All Runs 一律由服务端收窄；删掉旧的"只覆盖最近 100 条"本地过滤说明——`grep` 复核 `web/src` 已无 `not a complete historical index` / `apply only to loaded` |
| `tests/unit/test_unified_run_query_v3.py`（新增 163 行） | 覆盖信封字段、键集不重不漏、过滤条件变化后旧游标失效、未配置游标密钥时 `complete=false` 的降级口径 |

游标没有另起一套：仍用 `app/api/v3/ide_contract.py` 里既有的 `CursorCodec`（HMAC-SHA256，payload 里绑定
`scope_key` + 过滤条件快照 + 主体），**未配置 `CDA_IDE_CURSOR_KEY` 时不发游标、只报 `complete=false`**，
不退化成明文游标，也不允许前端本地切片冒充翻页。

### 二、跨 Run 持久通知（P6-c）

| 文件 | 真实改动 |
|---|---|
| `app/events/store.py`（+136 行） | `EventStore.feed()`：`(created_at, event_id)` 倒序键集读，探多一行才发游标；`NOTIFICATION_KINDS` 白名单（8 种）与 `MAX_FEED_LIMIT=100`、`EVENT_RETENTION_DAYS=7` 一并暴露给读侧 |
| `app/api/v3/unified_notifications.py`（新增 160 行） | `GET …/notifications` 只读列表端点：默认只给通知级种类，显式 `kinds` / `run_id` 可收窄；响应带 `retention_days` 与 `available_kinds`，payload 做脱敏投影 |
| `app/api/v3/app.py`（+8 行） | 注册该路由 |
| `web/src/components/activity/NotificationFeed.tsx`（新增 105 行） | All Runs 页的 "Workspace activity" 与 Run 详情页 "Persistent notifications" 共用它：显示 `X of Y recorded events`、`Load older events`、kinds 下拉、保留期话术 |
| `web/src/components/reports/RunActivity.tsx`（+9）、`web/src/pages/WorkspaceFlow.tsx` | 挂到 Runs 页与 Run 详情页 |
| `tests/unit/test_unified_notifications.py`（新增 272 行） | 匿名拒绝、种类白名单、游标翻页不重不漏、`run_id` / `kinds` 过滤、脱敏 |

通知**没有建第二份账**：读侧直接查状态机变更同事务写入的 `platform_run_events`，SSE 与持久列表是同一批行的两个视图。

### 三、报告子资源 UI 与前端资产（P6-d）

- `web/src/components/reports/ServerEvidence.tsx`（新增 304 行）：testcases / coverage / mutation / formal /
  synthesis / waveform 一律走 `SubResourceView{kind, availability, reason, payload}` 三态口径，
  `NOT_PUBLISHED` 与 `NOT_SUPPORTED` 原样显示并带服务端 `reason`，**缺产物时不显示 0、不显示空表、不显示任何推断数字**。
  这推翻了 P6-a 那节"子资源 UI 未接"的边界描述（见下面的更正）。
- `scripts/serve_web.py`（+31）与 `tests/unit/test_serve_web.py`（+51）：指纹化 `/assets` 用 `_ImmutableAssetFiles`
  显式下发 `public, max-age=31536000, immutable`（只给 200/206/304），删掉"构造参数不支持就静默退回无缓存头"的降级。

### 四、实机验收（P6-e）

#### 4.1 环境：真实隔离统一实例

| 项 | 实测值 |
|---|---|
| 启动器 | `scratch/tools/serve_unified_isolated.py --host 127.0.0.1 --port 8101 --suffix 1d68637d0302 --driver scratch.tools.p6e_seed_driver:run --keep-live` |
| 基础设施 | `cda-uni-mysql-1d68637d0302`（宿主端口 42901）、`cda-uni-minio-1d68637d0302`（宿主端口 48547）；库 `cda_unified_scratch_1d68637d0302`、桶 `cda-unified-scratch-1d68637d0302` |
| 同源前端 | `scripts/serve_web.py --dist web/dist --host 127.0.0.1 --port 8100`，`CDA_V3_UPSTREAM=http://127.0.0.1:8101` |
| 游标 | 注入 `CDA_IDE_CURSOR_KEY`（存 `scratch/tools/p6e-cursor-key.txt`，跨重启稳定），因此游标路由真实生效而非降级 |
| 受管执行 | 镜像 `cda-eda:unified-frozen-fifo-v6`（`sha256:c6483fee…`），每个 Run 由容器真实跑 Verilator + Cocotb |

顺带修掉复用同 suffix 时的三处硬阻断（都在 `serve_unified_isolated.py`）：端口改为从既有容器端口映射反查
（`_published_port`）、连接凭据从容器环境读回（`_container_env`）、基线目录已存在时跳过切换前备份与回填
（`backup()` 的 `mkdir(exist_ok=False)` 与 `prepare_unified_inventory` 对 `unified_*` 迁移标记的拒绝都会让第二次启动失败）。
另有一次 kill -9 后须等 Worker 会话租约（默认 30s）自然到期才能重建 worker loop，否则 `CONFLICT 该 Worker 已有有效会话`。

#### 4.2 造量：让两个读取面真实越过单页上限

`scratch/tools/p6e_seed_driver.py` 走**完整补丁闭环**（真实受管父 Run → 登记提案 → 审批 → 派生子 Run → 真实受管子 Run，
每轮 2 个 Run / 约 6 条事件），计数只读 `platform_unified_runs` 与 `platform_run_events` 的真实行：

```
[p6e] 种子后：Run = 56，通知事件 = 161
      （{'run_manifest_published': 56, 'patch_proposed': 27, 'patch_updated': 26, 'patch_decided': 26, 'run_child_created': 26}）
```

轮 22 出现 `PARENT_NOT_FAILED`、轮 26/27 出现 `ConflictError: EVIDENCE_MISSING`（父 Run 未失败时 `register` 拒收），
均按原样记进 `scratch/p6e_seed.json`，没有重试到成功为止、也没有剔除。前端两个跨 Run 页面的单页上限都是 50，
所以 56 / 161 意味着浏览器里看到的是**真实截断**，不是只靠单元测试证明。

#### 4.3 服务端 HTTP 取证（`scratch/tools/p6e_api_proof.py` → `scratch/p6e_api_proof.json`）

会话取自仓库既有回环夹具 `scratch/unified_h_browser.add_scratch_session_bootstrap` 签发的一次性票据
（仅 127.0.0.1、仅 scratch 库、Host 精确匹配、900 秒窗口、单次 pop）。两轮真实结果：

| 轮次 | 时点 | 结果 |
|---|---|---|
| 取证轮 1 | 浏览器审批之前 | **23/23 通过**（含 `token.bootstrap_read_ok` = 产品一次性本地开发令牌首次读到 `total=56`、二次使用 401「本地令牌已被使用」） |
| 取证轮 2 | 浏览器审批之后 | **23/24 通过**，唯一 FAIL 是 `token.bootstrap_read_ok`：该一次性令牌已在轮 1 被消费，服务端回 401——这恰好是单次使用生效的表现，新增的 `token.bootstrap_refusal_is_use_once` 单独记为 PASS；轮 1 的 JSON 已被轮 2 覆盖（另存 `scratch/p6e_api_proof.post-approval.json`），不补写 |

轮 2 的真实数字（全部来自服务端响应，非本地推断）：

| 检查 | 实测 |
|---|---|
| `runs.cursor_page_walk_disjoint` | total = **57**，逐页扫到 57 条，无重复无遗漏 |
| `runs.first_page_truncated` | `limit=2` → `has_more=true`、**`complete=false`** |
| `runs.order_newest_descending` | 时间戳序列严格倒序 |
| `runs.server_side_design_filter` | `design_id=bf419039…` → matched **2** < 57 |
| `runs.state_filter` | `states=PASSED` → total **27** |
| `runs.tampered_cursor_rejected` | 422 `INVALID_REQUEST`「分页游标无效，请重新查询」 |
| `runs.cursor_reuse_under_other_filters_rejected` | 422（游标绑定过滤条件快照） |
| `feed.anonymous_denied` | 401 |
| `feed.cursor_page_walk_disjoint` | total = **165**，扫到 165 条 |
| `feed.first_page_truncated` | `has_more=true`、`complete=false`、`retention_days=7` |
| `feed.order_desc_by_time_then_id` | `(created_at, event_id)` 二元组严格倒序 |
| `feed.run_id_filter` | 子 Run `42be1c34562f4c60a1dcf8af36499350` → matched 1 < 165 |
| `feed.kinds_filter` | `kinds=patch_decided` → matched **27**，`filters.kinds` 原样回显 |
| `feed.payload_redacted` | 全流 JSON 里无 `/mnt/`、`C:\`、`BEGIN PRIVATE KEY`、`password` |
| `reports.list_page_truncated` / `list_cursor_exhausts` | total **57**，游标可穷尽 |
| `reports.testcases_from_native_results_xml` | `availability=AVAILABLE`、rows **7**、`counts {tests:7, failures:0, skipped:0}`、`verdict=PASS`、`consistent=true`、source 指向清单登记的 `results.xml` 阶段产物 |
| `reports.absence_stated_not_faked` | coverage / mutation / formal / synthesis / waveform 全部 `NOT_PUBLISHED` + 服务端 reason + `payload is None` |

#### 4.4 真实浏览器走查（Chromium，同源入口 `http://127.0.0.1:8100`）

| 位置 | 页面原文 / 行为 |
|---|---|
| All Runs | `Showing 50 of 56 runs matching the current filters.` → 点 `Load more runs` → DOM 行数 **50 → 56**、文案变 `Showing 56 of 56 …`、按钮消失（截图 `artifacts/p6e-11-loadmore-runs.png`） |
| 设计过滤 | Design 下拉 32 个 option；选 `fb059c86…` → `Showing 0 of 0 runs…`；选 `01837881…` → `Showing 2 of 2 runs…`；实际请求 URL `…/runs?design_id=0183788174c140c39b9a7ed105da405a&order=newest&limit=50`（`p6e-12-design-filter.png`） |
| Workspace activity | `50 of 161 recorded events` → 点 `Load older events` → `100 of 161 recorded events`；kinds 下拉列出全部 8 种；保留期话术 `Events are retained for 7 days; older activity is pruned and is not a complete history archive.`；切 `patch_decided` → `26 of 26 recorded events`（`p6e-02-activity.png`） |
| Run 详情 | `Persistent notifications for this run` → `1 of 1 recorded events`，条目 `run_manifest_published`（`p6e-04-run-detail.png`） |
| Reports 索引 | `Showing 50 of 56 published reports matching the current filters.` + `Load more reports`（`p6e-05-reports.png`） |
| 报告详情 testcases | 表格 7 行全 `PASSED`；`7 tests · 0 failures/errors · 0 skipped · expected 7`；`Native verdict: PASS`（`p6e-06-report-testcases.png`） |
| 报告详情缺失口径 | Coverage / Mutation / Formal / Synthesis / Waveform 均显示服务端 reason（"该清单没有覆盖率产物；相关数字不会由仿真或形式结论推断。" 等），**页面上没有出现任何百分比或覆盖率/变异数字**（`p6e-07-report-absence.png`） |
| 浏览器里点审批 | 勾选"I reviewed the changed RTL and protected input hashes"后 `Approve patch` 才由 disabled→enabled；提交后提案 `State: proposed → approved`、Decision version `0 → 1`、Decision history `(0) → (1)`、提示 `Request accepted. Refreshing authoritative repair state; no verification verdict is implied.`；出现 `Create verification child run`，点出子 Run `42be1c34562f4c60a1dcf8af36499350`（`p6e-13/14/15-*.png`） |
| 子 Run 真实结果 | All Runs 文案变 `Showing 50 of 57 runs matching the current filters.`；该 Run 初始 `RUNNING` → 60 秒后 `PASSED`（耗时 26.6 s，服务端 `states=PASSED` 总数由 26 变 27） |
| 控制台 / 网络 | 无 4xx/5xx 请求，无红色 console 报错 |

**走查方法上的一个坑（记进档案）**：第一轮走查报出三处"异常"（Load more 不加行、设计过滤仍是 56、审批按钮恒 disabled），
复核后确认全是自动化工具直接改 DOM 属性但没有派发 React 合成事件造成的假象——真实点击复选框后 fieldset 与按钮同步解锁，
`select` 用 prototype setter + `change` 事件后请求里就带上了 `design_id`。产品代码没有为这三处做过修改。

### 五、门禁（本轮 P6-f 在当前工作树上重跑的真实输出）

| 命令 | 结果 |
|---|---|
| `npm run test`（Windows 侧 `web/`） | **83 files / 863 tests passed**，47.86s，exit 0（`scratch/tools/p6f_web_test.log`） |
| `npm run typecheck` | `tsc -p tsconfig.json` + `tsc -p tsconfig.node.json`，**0 条 error TS**，exit 0（`scratch/tools/p6f_web_typecheck.log`） |
| `npm run build` | **exit 0**，`built in 775ms`（仅既有 chunk 体积告警）（`scratch/tools/p6f_web_build.log`） |
| `python -m pytest tests/unit -q`（WSL） | **3347 passed in 101.64s**，exit 0（`scratch/tools/p6f_backend_unit.log`） |
| `python scripts/verify.py --only fifo-verify --only p55-gate`（WSL） | **exit 0**（`scratch/tools/p6f_verify_gate.log`）。fifo-verify 退出码 0（21.1s）：`tests=7 / failures=0 / skipped=0 / verdict=PASS`，`results_xml=artifact://run-fifo-cli/fifo_fifo_results/v4/results.xml`、`results_checksum=sha256:3cdb15e2…816343`（结论来自真实 results.xml 计数，非退出码）。p55-gate 退出码 0（1074.6s）：确定性单测 **67 passed**、红线 4 测试台/Reference Model checksum 未变、replay 基准 12 runs `fixable_runs=9, fix_rate=0.889, negative_ok=3, hidden_overfit=0, visible_pass_without_llm_calls=0` → `门禁通过`。`bug_fwft_dout` replay FAILED 与既有记录一致（两轮补丁被 `EDIT_RATIO_EXCEEDED` 拒，修复率只报告不作门禁），本轮未因此改代码 |
| `uv tool run --offline ruff check app tests` | **All checks passed!**，exit 0（`scratch/tools/p6f_ruff.log`） |
| `ruff check`（本轮改动的 4 个夹具/脚本：`serve_unified_isolated.py`、`p6e_seed_driver.py`、`p6e_api_proof.py`、`unified_h_browser.py`） | **All checks passed!**，exit 0 |
| `pytest tests/unit/test_unified_run_query_v3.py test_unified_notifications.py test_serve_web.py -q` | **35 passed in 20.86s**，exit 0 |

说明：`verify.py` 末行固定打印“ruff、严格测试、FIFO 真实仿真与 Phase 5.5 门禁均通过”，但本轮用了
`--only fifo-verify --only p55-gate`，该命令**并没有跑 ruff 与严格全量测试**；上表里的 ruff 是单独跑的
真实结果。严格全量（`pytest tests -q -W error`）未在本轮重跑，只有 `tests/unit` 全部 3347 例。

### 六、对既有小节的更正

1. 《P6 前端接线》"四、边界"第 1 条 **"子资源 UI 未接"已不成立**：`ServerEvidence.tsx` + `workspace.ts` 的子资源方法
   已接上并在实机报告页显示（见 4.4）。该节其余描述（服务端全量索引、`total` 口径）仍然成立。
2. 该节第 2 条 **"未做实机浏览器验收"已解除**，但见下面的残留边界——验收会话不是口令登录换来的。
3. 《P6 前端接线》里 `typecheck exit 2，23 条` 的旧口径已过时：现在两套 tsconfig 都是 0 错误。

### 七、残留边界（不得当作 P6 全部通过）

- **浏览器会话是回环夹具 mint 的一次性测试会话，不是 xtp111 的口令登录**：隔离实例跑 `local_token` 模式，
  `app/api/v3/deps.py` 只接受 `issuer == "local"` 且 kind 为 USER 的会话，而 `add_scratch_session_bootstrap` 历史上硬编码
  `issuer="scratch-session"`（服务于 enterprise/OIDC 走查），导致首轮 HTTP 取证全量 401。处理方式是给该**夹具**加带默认值的
  `issuer` 形参（默认口径不变，H7/H8/H9 不受影响），驱动显式传 `issuer="local"`；**没有**给任何产品路由加旁路，
  **没有**读取、推导或写入任何口令（仓库外凭据只有 scrypt 哈希）。因此"真实用户用口令登录后再走查"这一条仍属凭据型外部依赖。
- 产品侧一次性本地开发令牌在同一实例上只能取证一次（用过即失效，24h 内不重印）；`config/ide_acceptance.json` 里
  相关项要翻 `passed` 仍需 automated + integration 双证据，本节只是把证据补齐，不等于账本已翻牌。
- Coverage / Mutation 仍只有可用性口径（Phase 8 范围），实机页面上不会出现任何覆盖率或变异数字——这是刻意的，
  不是缺漏（红线 8）。
- 隔离栈与其容器（`cda-uni-{mysql,minio}-1d68637d0302`）验收后仍在运行，收口留到 P3 之前统一做；
  造量数据只落在这个隔离库里，未写入用户日常实例。
- 未 commit（HEAD 仍为 `fbaffea`）；`app/` 侧改动全部落在只读 API、事件读侧与工作流存储层，未动状态机写侧、Schema 迁移与历史数据。
