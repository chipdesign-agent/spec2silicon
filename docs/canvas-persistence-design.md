# Canvas 持久化设计（Draft → Revision）

> 性质：🔮 架构设计 + ✅ 现状审计 + ✅ 2026-11-28 落地补充。
> 状态说明：§2.1/§2.2 保留服务端 Draft 与 Workspace Canvas 落地前的历史审计；当前行为以 §2.4、§4.4 与 §8 为准。
> 上位文档：[`design-management-architecture.md`](./design-management-architecture.md)（§5 四层状态）。
> 相关：[`design-revision-and-snapshot-design.md`](./design-revision-and-snapshot-design.md)（提交时冻结什么）。

---

## 1. 三个必须分开的状态

| 层 | 名称 | 载体 | 可变 | 用途 |
|---|---|---|---|---|
| L1 | **Live**（实时编辑态） | 浏览器内存 `docRef` + undo/redo 历史栈 | 每个操作都变 | 交互、撤销、即时光标 |
| L2 | **Draft**（草稿） | 服务端 `platform_designs.draft_*` **+** 浏览器 IndexedDB/localStorage 本地副本 | 可覆盖，带版本 | 换设备/换标签页后继续编辑 |
| L3 | **Revision**（不可变版本） | MinIO blob + manifest + `platform_design_revisions` | 不可变 | 创建 Run、比较、恢复、追溯 |

**判据一句话**：Draft 可以被覆盖，Revision 只能被新建。任何"保存"按钮如果写的是 Revision，就不是保存；任何"提交"如果允许覆盖旧行，就不是 Revision。

### 1.1 Task / Plan / Run 是业务上下文，不是第四种草稿

```text
Design
  ├─ Draft → Revision（不可变执行输入，RTL 文本是唯一权威）
  └─ Verification Task（open | archived，长期业务上下文）
      ├─ Plan v1..vn（不可变执行配置）
      └─ Run 0..n（固定 Revision + Plan，唯一执行与证据来源）
```

- **Task 不保存独立 PASS/FAIL**；页面上的验证结论必须追溯到某次统一 Run 的已发布 Manifest 与真实 Cocotb `results.xml`。
- **Plan 不保存 RTL、验证包、约束或参数**；它只固定受管 Workflow Profile、资源请求、Top 默认值与 clamp 策略。
- **Run 仍由现有统一执行链创建**；Task/Plan 关联与 Run、binding、stage、edge、outbox 在同一事务写入。
- **Diagram 不是执行输入**；它只进入服务端 Draft，不生成 RTL，不进入 Revision identity，也不替代显式 Commit。

---

## 2. 现状审计 ✅

### 2.1 客户端草稿（历史审计：服务端 Draft 落地前）

| 事实 | 位置 |
|---|---|
| 块图草稿库名 `cda-rtl-canvas`，object store `drafts`，**按 design 名建键** | `web/src/lib/blockdiagram/drafts.ts:18-19` |
| 信封格式 `{v:2, saved_at, doc}`；`DRAFT_ENVELOPE_VERSION = 2` | 同上 `:20,48-52,166-169` |
| 降级链：IndexedDB → localStorage（键 `cda.rtlCanvas.v2.<design>`）→ 内存 | `:171-181` |
| v1 迁移：键 `cda.rtlCanvas.v1.<design>`，**迁移不删除原键**，解析失败保留原数据并报错 | `:21,213-229` |
| 自动保存去抖 `SAVE_DEBOUNCE_MS = 400`；读超时 `DRAFT_LOAD_TIMEOUT_MS = 3000` | `web/src/components/blockdiagram/useBlockEditor.ts:92-95` |
| 保存状态枚举 `loading/saved/saving/dirty/error`；IndexedDB 写失败**不回退** localStorage，直接显示错误 | `useBlockEditor.ts:99,306-326` |
| 块图文档模型：`CanvasDoc{schema:2, design, blocks, nets, block_order, net_order, cursor}` | `web/src/lib/blockdiagram/types.ts:83-92` |
| 页面明确"不读 run 证据、不执行任何东西，保存只写草稿存储" | `web/src/pages/BlocksPage.tsx:2-6` |
| RTL 文本草稿另存 localStorage，键 `cda.new-run-draft.v1`，写入时**剥离未知字段**（测试断言 token 不被持久化） | `web/src/lib/runDraft.ts:4`、`web/src/lib/consoleContracts.test.ts:31-38` |
| 第二套图模型 `DesignGraph`（`DESIGN_SCHEMA_VERSION=1`，`MAX_MODULES=64`、`MAX_PORTS_PER_MODULE=24`、`MAX_NETS=256`）与 `CanvasDoc` 并存 | `web/src/lib/rtlDesign.ts:11-62` |

**历史结论（已由 §2.4 修正）**：在当时的设计字节从未离开浏览器；清空站点数据会导致设计消失，且没有服务端对象可供审计。

### 2.2 服务端 Run Canvas（历史审计：Workspace 设计入口落地前）

| 事实 | 位置 |
|---|---|
| `CanvasView` 由服务端在读取 run 时重建：`_load(context, scope, base_run_id, attempt)` → 归档报告 | `app/api/v3/canvas.py:94` |
| `RunSnapshot` 文档字符串："Canvas 的唯一输入：由服务端从已归档报告重建，客户端不能自带" | `app/canvas/models.py:266-267` |
| `CanvasProjection` 的拓扑只能来自已批准 parser；没有 parser 时 `StructureStatus.DECLARED_ONLY/UNSUPPORTED`，**不得由信号名推断连线** | `app/canvas/models.py:147-183` |
| `NodeAnchor` 服务端重建，`graph_revision` 必须是 `sha256:` 形式，`node_id` 形如 `visible.1` | `app/canvas/models.py:354-357,39-41` |
| 唯一 Canvas 表 `platform_canvas_proposals`，存 **AI patch 提案**，正文在 Artifact；状态 `proposed/confirmed/expired/superseded` | `app/canvas/store.py:29,64-89` |
| 提案写入强制工作区级作用域；确认用 `status='proposed'` 条件更新挡重放 | `app/canvas/store.py:138-139,201-224` |
| 提案限额：≤8 文件、单文件 diff ≤64 KiB、总量 ≤256 KiB、指令 12 字符~8 KiB | `app/canvas/models.py:28-37` |

**历史结论（已由 §2.4 修正）**：当时的服务端 Canvas 只是“run 的事后视图”，与设计编辑入口方向相反。当前 Workspace 已增加独立的设计编辑入口；Run 投影仍只读，二者不共用数据。

### 2.3 命名冲突预警 ⚠️

`GET /v2/designs` 返回的是**注册表设计**（`DesignViewV2.from_profile`，`app/api/v2/app.py:322-328`），不是用户设计。新增用户设计端点时若也叫 `/v2/designs`，会在同一路径上产生两种语义。建议：

- 注册表：保持 `/v2/designs`（只读、来自仓库）；
- 用户设计：`/api/v3/workspaces/{tenant}/{project}/{workspace}/designs`（可写、工作区作用域、需要授权）。

### 2.4 当前落地状态（2026-11-28）

| 能力 | 当前行为 | 边界 |
|---|---|---|
| 统一入口 | `/canvas` 重定向到 `/workspaces`；主导航只保留 Workspace Canvas | `/canvas/local` 仅作为旧本地块图编辑器兼容入口 |
| 服务端 Draft | Workspace Design Canvas 读取/保存 `platform_designs.draft_json`，保存使用 `If-Match: <draft_version>` | 409 保留本地编辑并展示服务端版本，不自动合并或重试 |
| RTL 编辑 | Workspace 在同一 Draft 中编辑源文件、Top、验证包、入口文件、参数、端口与约束 | Diagram 与 RTL 是同一 Draft 的两个视图，但只有 RTL 文本进入 Revision |
| 保存与提交 | `Save server draft` 与 `Commit revision` 是两个显式动作 | 当前未启用 §3.2 的 5 秒服务端自动保存；400ms 本地自动保存仍只服务于 `/canvas/local` |
| 本地草稿导入 | `DraftStore.list()` 只读枚举 IndexedDB/localStorage/memory；用户显式选择并点击 `Apply selected diagram` | 只替换服务端 Draft 的 `diagram`，不覆盖 RTL、参数、端口或约束，不删除本地原稿 |
| Task / Plan | Workspace Canvas 可选择、创建、归档 Task，追加不可变 Plan，查看 Task Run 历史 | Task 状态不是验证结论；Archived Task 禁止追加 Plan 与新 Run |
| New Run | Task 入口只预填 Task/Plan，用户必须显式选择已提交 Revision | Plan 的 `top_module=null` 原样提交，不自动替换成 Revision Top |
| 结果导航 | Run Detail 显示 Task/Plan、Manifest 与真实结果，并可返回 Task Canvas | 形式、静态或后端流程结果不能替代仿真 PASS |

---

## 3. 目标持久化模型 🔮

### 3.1 服务端 Draft：写 MySQL，不写 ArtifactStore

这是一个**反直觉但必要**的选择，先给结论再给理由。

| 方案 | 做法 | 优点 | 致命问题 |
|---|---|---|---|
| A（推荐） | Draft 正文存 `platform_designs.draft_json MEDIUMTEXT`，配 `draft_checksum` + `draft_version` | 频繁小写、单行更新、天然支持乐观锁；无对象增长 | 正文在 MySQL（与"字节进 MinIO"的总原则有张力） |
| B | Draft 每次保存 `put_bytes` 到 ArtifactStore，`platform_designs.draft_json` 只存指针 | 与字节权威原则一致 | `ArtifactStore` **只增版本**（`_allocate_version` 每次 `mkdir` 新版本目录，审计 §5.2），而 MinIO 后端**没有单对象删除能力**（审计 §2）。400ms 去抖的自动保存 = 无限对象增长，且无 GC 手段 |
| C | Draft 完全不放服务端，只做浏览器 + 导出/导入 | 零成本 | 不满足"换设备继续编辑"与"未保存修改检测" |

**选 A 的依据**：
1. `platform_runs.request_json` 已经用 `MEDIUMTEXT` 存过最大 8 MiB 的设计输入（`V2RunRequest.rtl` 可为 `BundleTextInput`，`api/v2/schemas.py:96,129-132`；`service.py:282`），所以"设计正文进 MySQL"在本项目中**已有先例**，不是新原则。
2. Draft 是**可变工作状态**，不是 Artifact；它的历史价值由 Revision 承担，因此不需要内容寻址、不需要不可变、不需要 MinIO。
3. 大小可控：块图 `CanvasDoc` 与 RTL 文本合计沿用 8 MiB 限额（与 `MAX_BUNDLE_BYTES` 同量级）。

`draft_json` 建议结构（服务端唯一权威，客户端不能塞额外字段）：

```json
{
  "schema": 3,
  "design_id": "3f6c...",
  "base_revision_id": "b1a2... | null",
  "top_module": "fifo",
  "entry_file": "rtl/fifo.sv",
  "files": [{"path": "rtl/fifo.sv", "role": "source", "text": "..."}],
  "include_dirs": ["rtl"],
  "parameters": {"DATA_WIDTH": 8},
  "declared_ports": [{"name": "clk", "direction": "input", "width": 1}],
  "diagram": {"schema": 2, "blocks": {...}, "nets": {...}, "block_order": [], "net_order": [], "cursor": {"block": 0, "net": 0}},
  "design_configuration": {"verification_package": "legacy", "synthesis": {"target": "generic", "clock_period_ns": 10}, "formal": null},
  "toolchain": {"execution_target": "default@verilator"}
}
```

`schema:3` 而非 2：与现有 `CanvasDoc.schema:2`、`DesignGraph` v1 明确区分，避免把两套客户端模型混成一个版本号。服务端只做**结构校验 + 限额 + 路径安全**（复用 `logical_path`/`_check_layout`），不做"图→RTL"推导。

**三个字段的级别必须分清**：`design_configuration` 是设计级基准（提交时进快照 identity）；`declared_ports` 是显式声明的端口（同属设计级，为 `null` 则结构 Diff 只能报 `unknown`）；`toolchain` 仅作 UI 预填，**不是** Draft 的权威内容——真正生效的工具链与 `simulation{seed,timeout,...}` 由每次 run 的 `run_overrides` 决定，写入 binding 的 `run_overrides`（`toolchain_json` 是它的查询投影）与 `config_hash`（总纲 §5.5）。

### 3.2 保存语义

| 触发 | 频率 | 目标 | 冲突策略 |
|---|---|---|---|
| 本地自动保存（现状保留） | 400 ms 去抖 | IndexedDB | 无（单标签页权威） |
| 服务端自动保存（新增，可关） | 5 s 去抖 + 失焦 + 页面隐藏 | `PUT .../draft` | `If-Match: <draft_version>`；409 即停止自动保存并提示 |
| 手动保存 | 用户点击 | 同上，强制一次 | 同上 |
| 关闭页面 | `visibilitychange`/`beforeunload` | `navigator.sendBeacon` 或同步 fetch | 失败只提示，不阻塞关闭 |

**为什么服务端自动保存要 5 s 而不是 400 ms**：每次保存是一次 MySQL UPDATE + 全量 JSON 校验；8 MiB 正文在 400 ms 节奏下会造成持续写放大。400 ms 只服务于本地内存/IndexedDB。

**为什么不用"最后写入者赢"**：设计丢失是不可接受故障。`draft_version` 单调递增，`UPDATE ... WHERE draft_version = :expected` 影响 0 行即冲突；服务端返回当前 `draft_version` + `draft_checksum` + `updated_by/at`，前端展示三方选择（保留本地/采用服务端），**不自动合并**。

### 3.3 Draft → Revision 提交

```
POST .../designs/{design_id}/revisions
{ "expected_draft_version": 42, "message": "...", "top_module": "fifo" }
```

服务端步骤（顺序不可调换）：

1. 读 design 行，校验 `draft_version == expected_draft_version`（否则 `ConflictError`）。
2. 取 `draft_json`，按 `design-revision-and-snapshot-design.md` §3.1 逐文件哈希 → 组装 identity → `snapshot_hash`。
3. 落字节（`put_bytes`，命名空间 `design-<design_id>`）。
4. 单事务：`INSERT revision`（`UNIQUE(design_id, snapshot_hash)`）+ `UPDATE platform_designs SET head_revision_id, head_seq, draft_version = draft_version + 1 WHERE draft_version = :expected_draft_version`（CAS 影响 0 行即 409，见快照文档 §3.1）。
5. 返回 `{revision_id, seq, snapshot_hash, created_at, idempotent: bool}`。

**提交不清空 Draft**：用户可以继续基于同一 Draft 编辑并提交第 N+1 个 Revision。Draft 的 `base_revision_id` 更新为刚提交的 revision（便于 UI 显示"相对 v7 有修改"）。

**提交失败不产生 Revision**：第 3 步失败 → 无 revision 行；第 4 步失败 → 对象成为孤儿（内容寻址、幂等可复用），无 revision 行。两种情况都不会出现"revision 指向缺失字节"。

### 3.4 历史查询 / 比较 / 恢复

| 能力 | 实现 | 禁止 |
|---|---|---|
| 历史列表 | `SELECT design_revision_id, seq, snapshot_hash, design_config_hash, files_digest, created_by, created_at, message FROM platform_design_revisions WHERE design_id=? ORDER BY seq DESC LIMIT ?`（游标用 `seq`） | 不读 manifest 正文（列表页不拉 8 MiB） |
| 单版本详情 | `read_revision`（含 verify-on-read，见快照文档 §3.3） | 不缓存"校验通过"结论跨请求 |
| 比较 | `GET .../revisions/{a}/diff/{b}`，只比较**输入**（文件/端口/层次/配置/哈希），见 `design-provenance-and-revision-diff.md` | 不复用 Regression（结果）比较逻辑 |
| 恢复 | `POST .../revisions/{rev}/restore` → 以该 revision 的 identity 为内容**新建**一个 revision（`parent_revision_id = head`），或先写入 Draft 让用户确认后再提交 | 绝不把 `head_revision_id` 指回旧行，绝不改旧行 |

**恢复的两种语义要显式选择**（建议默认前者）：
- 语义 A「回滚」：直接用旧内容生成新 revision（`seq=N+1`，内容与旧版相同 → 若 `UNIQUE(design_id, snapshot_hash)` 命中，则返回旧 revision，`seq` 不变）。这会产生"想新建但实际复用旧行"的困惑。
- 语义 B「恢复为草稿」：把旧内容复制进 Draft，用户可改后再提交。**推荐 B**：它保证"每次提交都是用户显式意图"，也让 `UNIQUE(snapshot_hash)` 只服务于幂等而非回滚。

### 3.5 与 AI 提案（`platform_canvas_proposals`）的边界

| | Draft | Proposal |
|---|---|---|
| 谁产生 | 用户编辑 | LLM/Agent 输出（`POST .../runs/{id}/canvas/proposals`） |
| 作用对象 | Design（跨 run） | 某次 run 的某节点（`base_run_id` + `node_id` + `graph_revision`） |
| 是否可执行 | 否，只是编辑态 | 确认后生成 `RerunPlan`（new_run/resume） |
| 生命周期 | 可变直到提交 | `proposed → confirmed/expired/superseded`，只翻转不改正文 |
| 表 | `platform_designs.draft_json` | `platform_canvas_proposals`（不动） |

**唯一的连接点**：用户可以把提案 diff 应用到 Draft（前端行为），再提交为 Revision。服务端不提供"提案 → revision"直通，否则等于让 LLM 绕过人工确认写入不可变历史。

---

## 4. API 契约草案 🔮

| 方法 | 路径 | 语义 | 幂等 |
|---|---|---|---|
| GET | `/api/v3/workspaces/{t}/{p}/{w}/designs` | 列表（含 head_seq、draft_version、updated_at） | 是 |
| POST | `.../designs` | 创建（`design_key` 唯一；可空白或从模板初始化） | `Idempotency-Key` |
| GET | `.../designs/{design_id}` | 元数据（不含 draft 正文） | 是 |
| GET | `.../designs/{design_id}/draft` | 取草稿（含 `draft_version`、`draft_checksum`） | 是 |
| PUT | `.../designs/{design_id}/draft` | 覆盖草稿，必须带 `If-Match: <draft_version>` | 条件写 |
| POST | `.../designs/{design_id}/revisions` | 提交（`expected_draft_version`） | 内容幂等 |
| GET | `.../designs/{design_id}/revisions` | 历史（游标 `seq`） | 是 |
| GET | `.../designs/{design_id}/revisions/{rev}` | 详情（manifest + verify） | 是 |
| GET | `.../designs/{design_id}/revisions/{a}/diff/{b}` | 输入比较 | 是 |
| POST | `.../designs/{design_id}/revisions/{rev}/restore` | 恢复为草稿 | `Idempotency-Key` |
| POST | `.../designs/{design_id}/runs` | 用指定 revision 建 Run；可同时绑定 Task/Plan（见 §4.4） | `Idempotency-Key` |

所有路径都要求工作区级 `ResourceScope`（`scope.py:146-163`），并复用现有 `_authorize(identity, context, scope, action, target_type, target_id, request)` 模式（`app/api/v3/canvas.py:93`）。当前设计写复用 `Action.REFINE_RTL`；Task/Plan 写使用 `Action.MANAGE_VERIFICATION_TASK`，Run 创建仍使用 `Action.CREATE_RUN`（见 §4.4）。

### 4.1 P1-A 落地状态 ✅

已实现于 `app/api/v3/designs.py`（`register_design_routes`），契约模型在
`app/api/v3/schemas.py` 的“设计（Draft → Revision）”段：

| 方法 | 路径（`{ws}` = `/api/v3/workspaces/{tenant}/{project}/{workspace}`） | 状态 | 与草案的差异 |
|---|---|---|---|
| GET | `{ws}/designs` | ✅ | 支持 `limit`/`include_archived`；不选 `draft_json` |
| POST | `{ws}/designs` | ✅ | 只登记元数据（`design_key`/`top_module`/`display_name`），**不写草稿**；`design_id` 服务端生成 |
| GET | `{ws}/designs/{id}` | ✅ | `top_module` 取 head revision（设计行只是登记时快照），附 `head` 摘要 |
| GET | `{ws}/designs/{id}/draft` | ✅ | 首次保存前返回 `draft: null` + `version: 0`（不返回 404） |
| PUT | `{ws}/designs/{id}/draft` | ✅ | `If-Match: <draft_version>` **必填**；缺失 422、不符 409（`context.actual` 带当前版本） |
| POST | `{ws}/designs/{id}/revisions` | ✅ | 新 revision 返回 **201**，同内容幂等返回 **200** + `created=false`；陈旧版本 409 |
| GET | `{ws}/designs/{id}/revisions` | ✅ | `limit` ≤200，游标 `before_seq`，`next_before_seq` 为下一页游标 |
| GET | `{ws}/designs/{id}/revisions/{rev}` | ✅ | 不返回原始 manifest/`ArtifactRef`（位置类字段不出 API），只给派生字段与 `manifest_checksum` |
| POST | `{ws}/designs/{id}/revisions/{rev}/restore` | ✅ | 语义 B（只写 Draft）；用 `expected_draft_version` 做 CAS，未用 `Idempotency-Key` |
| POST | `{ws}/designs/{id}/runs` | ✅ | 已由统一 Run 入口提供；`design_revision_id` 必填，Task/Plan 成对可选，见 §4.4 |
| GET | `{ws}/designs/{id}/revisions/{a}/diff/{b}` | ✅ | P1-B：只比较输入（文件/端口/约束/参数/配置/哈希），见 §4.2 |

三条刻意约束：

1. **Action 复用 `REFINE_RTL`**（读用 `READ`）。新增 `Action.EDIT_DESIGN` 需要同时改
   `MIN_ROLE` 与 `AUDITED_ACTIONS`，属跨模块决策，留到 P2 与企业链绑定一起做；
2. **revision 详情不含 `ArtifactRef`**：现有“字节契约例外”只覆盖 `/v2/runs/{id}/artifacts`
   与 report，设计详情不走该例外；完整性靠 `manifest_checksum` + 服务端 verify-on-read；
   权威字节被篡改时返回 5xx（`ARTIFACT_INTEGRITY_ERROR`），不返回降级结果；
3. **提交/恢复都不需要 `Idempotency-Key`**：真正防重的是 `expected_draft_version`
   （CAS）与 `UNIQUE(design_id, snapshot_hash)`（内容幂等），两者都由存储层强制。

另有一条已知差异：提交成功后服务端**不自动改写** Draft 的 `base_revision_id`
（§3.3 末段未实现）——写入它等于在提交事务之外再改一次草稿行，会与并发保存的 CAS 抢版本；
前端应以 `GET .../designs/{id}` 返回的 `head` 自行展示“相对 vN 有修改”。

### 4.2 P1-B 两个 Diff 端点 ✅

| 方法 | 路径 | 数据源 | 响应模型 |
|---|---|---|---|
| GET | `{ws}/designs/{id}/revisions/{a}/diff/{b}` | 两侧 `DesignService.read_revision`（verify-on-read） | `RevisionDiff` |
| GET | `{ws}/regression/diff?base=&compare=&attempt_base=&attempt_compare=` | `platform_run_design_bindings` + 归档报告 + 依赖清单 | `RegressionDiff` |

两条硬约束：

1. **不共享数据路径**：Revision Diff 的输入只有 revision 快照，函数签名里没有任何
   run/report/binding；Regression Diff 的输入只有 run 证据，不接收 manifest 或 revision。
   两边都不存在“用另一边的数据补全”的分支；
2. **不猜结构**：Revision Diff 只有在两侧都带 `declared_ports` 时输出端口/模块差异，否则
   `structure.source="unknown"`；`hierarchy` 恒 `unverified`（当前没有 `ToolTopology`
   持久化通道），禁止用正则从 RTL 反推。

`diff_digest` 是响应体的 canonical hash（剔除 `diff_digest` 自身），同一对输入两次调用
必须一致；它可被评论/报告引用，但**不**是任何 PASS 的依据。

### 4.3 P2-A 派生索引与提案关联三个端点 ✅

实现在 `app/api/v3/design_index.py`（`register_design_index_routes`），契约模型在
`app/api/v3/schemas.py` 的“设计（Draft → Revision）”段末尾（`DesignFileIndex*V3`、
`DesignProposal*V3`）。三个端点全是**派生读/重建**，没有写 revision 的路径。

| 方法 | 路径 | 数据源 | 授权 | 备注 |
|---|---|---|---|---|
| GET | `{ws}/designs/{id}/files?path=&digest=&limit=` | `platform_design_files`（派生索引） | `Action.READ` | `path`/`digest` **至少一个**，两者都缺 422（不做全表扫）；`total` 为命中总行数，非本页条数 |
| POST | `{ws}/designs/{id}/files/rebuild` | 遍历 revision（verify-on-read）→ 投影 → 比索引 | `require_csrf` + `Action.REFINE_RTL` | `{"dry_run": true}` 只报缺口不写库；`consistent=true` 表示无缺口 |
| GET | `{ws}/designs/{id}/proposals?revision_id=&limit=` | `binding → run → platform_canvas_proposals` | `Action.READ` | `revision_id` 必须属于该设计，否则 404 |

提案关联的四态判定（`app/design/proposal_link.py`）：

| 状态 | 条件 | 原因码 |
|---|---|---|
| `valid` | `proposal.rtl_checksum` == 该 revision `entry_file` 在索引中的 `file_digest` | `rtl_matches_revision` |
| `invalid` | 提案无 `rtl_checksum` / 索引缺 entry 行 / 摘要不等 | `proposal_rtl_missing` / `index_missing` / `proposal_rtl_mismatch` |
| `dangling` | 提案引用参数中的 revision，但该 revision 不存在或不属于该设计 | `revision_missing` |
| `legacy` | run 无 `platform_run_design_bindings` 行 | `run_without_binding`（**不参与**按设计列出） |

两条硬约束：

1. **不用 `design_id` 当外键**：`platform_canvas_proposals.design_id` 是注册设计名（如 `fifo`），
   不是 32 位十六进制主键；关联只能走 `binding → run`，禁止“设计名 + 最近 revision”猜测；
2. **索引不反向污染权威**：重建只覆盖 `platform_design_files`，revision 行、manifest、
   `snapshot_hash` 零变更（集成用例逐列比对）。

### 4.4 Verification Task / Plan 与统一 Run（2026-11-28）✅

`{ws}` = `/api/v3/workspaces/{tenant}/{project}/{workspace}`。

| 方法 | 路径 | 语义 | 授权 / 并发 |
|---|---|---|---|
| GET/POST | `{ws}/designs/{design_id}/tasks` | Task 列表 / 创建（可带 `initial_plan`） | 读 `VIEW_DESIGN`；写 `MANAGE_VERIFICATION_TASK`（≥ DEVELOPER） |
| GET/PATCH | `{ws}/designs/{design_id}/tasks/{task_id}` | 详情 / 修改名称、描述、`open\|archived` | PATCH 必须带 `If-Match`；陈旧版本 409 |
| GET/POST | `{ws}/tasks/{task_id}/plan-versions` | Plan 时间线 / 追加不可变版本 | 新内容 201；同规范化内容 200 + `created=false` |
| GET | `{ws}/tasks/{task_id}/plan-versions/{plan_version_id}` | 固定 Plan 详情 | 跨 scope、Design、Task 统一 404 |
| GET | `{ws}/tasks/{task_id}/runs` | Task 的 Run 历史 | `VIEW_EXECUTION` |
| POST | `{ws}/designs/{design_id}/runs` | 统一 Run 创建，可附 Task/Plan | `CREATE_RUN` + CSRF + `Idempotency-Key` |

Run 绑定的硬约束：

1. `verification_task_id` 与 `verification_plan_version_id` 必须同时提供或同时为空；Task 必须属于当前 scope/Design，Plan 必须属于该 Task。
2. 请求中的 Profile、资源、Top、clamp 必须与 Plan 逐项一致；`top_module=null` 也必须保持 `null`，不能回退成 Revision Top。
3. Run 固化 Task ID、Plan ID、Plan 版本号与 Plan checksum；幂等指纹包含这些身份。同键同上下文返回原 Run，同键不同上下文返回 409。
4. Task/Plan 行锁复核与 Run 图写入同事务；Archived Task 拒绝追加 Plan 与新 Run，但归档前 Run 的同键重放仍成功。
5. 历史 Run 的四个 Task/Plan 字段均为空；`LogicalRun` 要求四字段全部有值或全部为 `None`。
6. 数据库仅追加 `unified_11_verification_tasks`；服务启动只读校验 schema，请求路径不做 DDL，不引入级联删除。

---

## 5. 前端改动点（历史评估与当前落地）✅

| 位置 | 当前落地 | 仍需保留的边界 |
|---|---|---|
| `web/src/lib/blockdiagram/drafts.ts` | `DraftStore` 保留本地 `load/save/clear`，新增只读 `list()`；三种本地后端均可枚举 | 服务端 Draft 由 Workspace API 管理，`DraftStore` 不直连网络、不删除本地原稿 |
| `useBlockEditor.ts` | `hosted` 模式只通知上层；本地自动保存仍用于 `/canvas/local` | Workspace 的网络保存与 409 处理在 `WorkspaceFlow`，不得把 `error` 静默改回 `saved` |
| `BlocksPage.tsx` | 旧本地块图编辑器迁到 `/canvas/local` | 主导航不再暴露第二条工作线；该页仍不执行 EDA |
| `WorkspaceFlow.tsx` | 已接通服务端 Draft、RTL 源文件、Save/Commit、Task/Plan、本地导入与 New Run | 切换 Task/Plan 只更新查询参数，不重建整个 DraftEditor；所有提交均为显式动作 |
| `pages/CanvasPage.tsx` | 展示 run 投影（`canvasV2.ts` 的 `buildV2Projection/…/buildV2Anchors`） | 与编辑视图分区，不复用同一 store；投影数据只读 |
| `lib/runDraft.ts` | 旧 RTL 文本草稿仍保留兼容 | 统一 New Run 从已提交 Revision 读取固定输入，不把 localStorage 当作执行权威 |
| `components/BundleEditor.tsx` | Workspace 已有源文件编辑区 | 不新增块图→RTL emitter，不重写第二个执行输入模型 |

**当前边界（已落地）**：Workspace Canvas 同时编辑块图与 RTL 源文件；`/canvas/local` 仍只编辑块图。没有新增块图→RTL emitter，Diagram 不会生成或改写 RTL。**Revision 的权威永远是 RTL 文本**（因为 cocotb/verilator/sby 只认文本），块图不得成为第二权威。

---

## 6. 不变量与验收断言

| # | 断言 | 验证方式 |
|---|---|---|
| A1 | 清空浏览器数据后，Draft 可从服务端完整恢复（逐字节一致） | 导出 `draft_checksum` 比对 |
| A2 | 两个标签页并发保存，后者收到 409，且服务端正文等于前者 | 并发脚本 + `draft_version` 单调 |
| A3 | 提交 Revision 后，Draft 仍可继续编辑；再次提交产生 `seq+1` | 自动化用例 |
| A4 | 提交失败（快照写入抛错）后，`platform_design_revisions` 无新行 | 注入故障 |
| A5 | 同内容提交两次 → 同一 `revision_id`，`created=false` | 幂等用例 |
| A6 | 恢复旧版本走"写入 Draft"路径，历史 revision 行零变更 | 行 checksum 前后比对 |
| A7 | 服务端 Draft 校验拒绝 `..`、绝对路径、大小写碰撞、>8 MiB | 与 `_check_layout` 同一批用例 |
| A8 | 提案正文永不写入 Draft 或 revision（除非用户显式应用） | grep 写路径 |
| A9 | Task 状态不能产生独立 PASS/FAIL；结论必须指向固定 Run 的真实证据 | API/UI 检查 + Manifest/XML 对账 |
| A10 | Task/Plan 成对绑定，scope、Design、Revision、Plan 归属一致，参数逐项匹配 | 正例与跨 scope/Design/Task 负例 |
| A11 | Plan 不可变；同内容幂等复用；`top_module=null` 原样进入 Run 请求 | 内容 checksum 与请求绑定断言 |
| A12 | Archived Task 禁止追加 Plan 与新 Run，旧 Run 重放与历史读取仍成功 | 归档前后 API 负例与数量对账 |
| A13 | 本地草稿只能显式导入，且只替换 Draft 的 `diagram` | IndexedDB 原稿与 RTL/参数/端口/约束前后对比 |
| A14 | Canvas 不执行 EDA、不自动 Commit、不自动启动 Run | 浏览器网络路径与显式动作验收 |

---

## 7. 风险

| # | 风险 | 缓解 |
|---|---|---|
| R1 | MySQL 存 8 MiB JSON 拖慢列表/备份 | 列表查询**不选** `draft_json`（显式列清单）；超大设计降级为"仅本地草稿 + 手动上传" |
| R2 | 服务端 Draft 与本地 IndexedDB 分叉 | 以 `draft_checksum` 判定；分叉时展示两者差异，不自动合并 |
| R3 | 自动保存与提交竞争（提交读到的 Draft 正在被改） | 提交用 `expected_draft_version` 做 CAS，提交成功同时 `draft_version + 1`；提交事务内不再读 Draft |
| R4 | 两套图模型长期并存 | 明确 `CanvasDoc(schema:2)` 为唯一编辑模型；`DesignGraph` 只作为导入/兼容路径，P2 收敛 |
| R5 | 用户以为"保存 = 提交" | UI 文案与状态必须区分：`已保存草稿` vs `已提交 v7`，且 Run 只能基于 `v7` |

---

## 8. 2026-11-28 真实验收证据 ✅

隔离环境：MySQL `cda_unified_scratch_34d34a1c9a2b`、MinIO `cda-unified-scratch-34d34a1c9a2b`、本地镜像 `cda-eda:unified-scratch-yaml603` 与 `cda-eda:unified-frozen-fifo-v6`。未触碰共享 `cda_test`、`cda_main` 或既有 MinIO 桶。

| Run | Revision | Plan | Cocotb | `results.xml` SHA-256 | Manifest v4 SHA-256 |
|---|---|---|---|---|---|
| `1deb10f5eaad4513975d77236ef18112` | seq 1 / `a815b373e3724e41b72294cb46f806b0` | v1 | 7/0/0 | `2b4608eb9e24e908eb292beddd4859d3b3ceda1b774cf07a98387aa6b85517d7` | `03fdad678c69b5d91ca75fa11ee2e1b742ce3322f70523368fcc0cb582d54917` |
| `ae12a7affcf44dabbbe6d49aa5ea930c` | seq 2 / `8ae0e37a34114cee906eea555dc5501b` | v2 | 7/0/0 | `67a6a0133f45885e50c26f2b09cc054f08c591f9c4dbc4e59b3d3460de8300bd` | `3709728a042af91ca2c30189b6302147b94c1b4decb47d13768d17d33aaf40e7` |
| `244fb129bd4f4aff88405ea3323f0fe1` | seq 3 / `bde37a238ce94e8ca13d600692eedc41` | v2 | 7/0/0 | `51ff669bd5df47c26de8fb3d07f12e8ce2b3001c26cea32c83802598b89f8dfd` | `f5f6fc7f06b643d06577c0ff6eee82c99e4b5354fbace7f9f07137f798e6d867` |

- API 负例：同键重放 200；同键换 Task/Plan 409；Plan 参数不符 409；Task/Plan 只给一半 422；跨 Design/scope/Task 404；Viewer 创建 Task、追加 Plan、创建 Run 均 403，且 Task/Plan/Run 数量不变。
- 归档负例：追加 Plan 409、新 Run 409、旧幂等键重放成功；归档后仍可读 2 个 Plan 与 3 个 Run。
- 浏览器：`http://127.0.0.1:8080` 真实完成本地草稿编辑、显式导入、服务端保存、Revision seq 3、Task/Plan v2 New Run、PASSED 结果下载与返回 Task 六步；`top_module=null` 原样绑定。
- 证据：`artifacts/verification-task-34d34a1c9a2b/acceptance-report.json`、`browser-acceptance.json`、六张 `browser-step*.png`、三份 `final-run-*-manifest.json` 与 `final-run-*-results.xml`。
- 独立复核：`/home/aw/.venvs/cda/bin/python -B -m scratch.verify_verification_task_evidence` 退出 0，重新计算六份摘要并用 `assess_results_bytes(..., expected_tests=7)` 确认三份 XML 均为 7/0/0。
- 下载边界：浏览器已点击两个下载按钮并核对 HTTP 200、响应长度、`X-Artifact-Checksum` 与实际字节；浏览器工具未暴露持久化目录，因此最终由同一隔离服务的 Owner 会话重新下载归档，不把“未落盘”伪写成“已保存到 Downloads”。
- 恢复边界：首次服务在浏览器链路完成后因 30 分钟会话到期返回 401；使用同一 scratch 容器与数据、新会话只补跑归档负例和证据收集，未重跑或改写已通过的业务链路。
