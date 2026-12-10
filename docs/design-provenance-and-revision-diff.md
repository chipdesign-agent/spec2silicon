# Design Provenance 与 Revision / Regression Diff

> 性质：🔮 架构设计 + ✅ 现状审计。未修改任何代码。
> 上位文档：[`design-management-architecture.md`](./design-management-architecture.md)，绑定字段见 [`run-design-binding-design.md`](./run-design-binding-design.md)。
> 本文回答两件事：**产物如何反查版本**，以及 **"比较设计输入"与"比较执行结果"为什么必须是两个功能**。

---

## 1. 目标 provenance 链

```
DesignProject(tenant/project/workspace)
  └─ Design(design_id, design_key)
      └─ DesignRevision(design_revision_id, seq, snapshot_hash, design_config_hash)
          └─ Snapshot(manifest 对象, 内容寻址)
              └─ Files(blob, 内容寻址, 逐文件 sha256)
                  ↑ inputs
Run(run_id) ──binding(binding_checksum)──┘
  ├─ Job(job_id, attempt, fencing_token)
  │   └─ Execution(execution_id, container_id, image, argv, stats)
  │       └─ Artifact(ArtifactRef: run_id/name/version/filename, checksum)
  │           └─ Manifest(逐产物清单)
  └─ Report(WorkflowReportV2)
```

任意正式产物必须能沿 `Artifact → Run → Binding → Revision → Design` **四跳**返回，且每一跳都有哈希可校验。

---

## 2. 现状：哪些产物现在无法反查版本 ⚠️

| 产物 | 现在能查到什么 | 查不到什么 |
|---|---|---|
| RTL 候选文件（`ArtifactKind.RTL`） | 所属 `run_id`、版本、checksum；报告里有 `rtl` 引用 | 该 RTL 来自哪个"设计版本"；同一 revision 的其它 run 是否用过同样字节 |
| 仿真报告 `WorkflowReportV2` | `design`（名字）、`specification`、`rtl`、`rtl_bundle`、`parameters`、`verification_package`、`resumed_from`（`workflow/v2/schemas.py:769-788`） | `design_revision_id`、`snapshot_hash`、`design_config_hash`、`binding_checksum` |
| 依赖清单 `DependencyManifest` | `design`/`rtl`/`rtl_bundle`/`specification`/`environment`/`configuration`/`verification_digest`/`candidate_digest`/`specification_digest`/`profile_checksum`/`files`（见 `services.py:333-345`、`service.py:132-166` 的校验） | revision 身份 |
| Netlist / 波形 / 覆盖率 / 变异 / 形式证据 | 各自是 `ArtifactRef`，靠 `run_id` 前缀归属 | 同上；且 v2 路径 **`environment` 恒 unknown**（审计 §3.4） |
| 企业链路执行产物 | `platform_executions` + `ScopedArtifactStore(base_run_id, attempt)` | job 与 run 之间只有字符串；`approved_payload` 无设计身份 |
| 导出包 | `export_project` 产出的打包 Artifact | 不含 revision/binding 身份 |

**结论**：现有 provenance 是"**run 中心**"的，不是"**design 中心**"的。`design` 字段是一个名字，无法回答"这次跑的是第几版"。

---

## 3. Manifest 扩展（最小侵入）

### 3.1 `WorkflowReportV2` 增字段 🔮

```python
design_revision_id: str | None = None     # 32hex；历史 run 为 None
snapshot_hash: str | None = None          # sha256:<64hex>
design_config_hash: str | None = None     # 设计级配置摘要（快照内）
binding_checksum: str | None = None       # 绑定行全字段 canonical hash
```

这四项是**追溯身份集**，与总纲 §5.5 一致。run 级 `config_hash` **不重复写入报告**：它只能来自 binding 行，重复存会产生第二个权威（报告与绑定行可能不一致）。

全部带默认 `None`：历史报告可继续反序列化（`FrozenModel` 的 `extra="forbid"` 只拒绝**多余**字段，不拒绝缺失可选字段）。`schema_version` 保持 2，避免触发"契约不兼容 → `request=None`"式的降级（`service.py:645-650`）。

**禁止**把 revision 身份塞进 `options` 或 `parameters` 之类的"借用字段"——那会让 options 的语义漂移。

### 3.2 `DependencyManifest` 增字段 🔮

同上四个字段。`DependencyManifest` 已经是"可复用性判定"的依据（`services.py:333-345` 用它判断能否复用完整工程仿真），加入 revision 身份后，"同 revision 同配置才能复用"变成显式条件，不再依赖 `candidate_digest` 的间接推断。

### 3.3 独立 `provenance.json`（可选）

若不愿改两个 Pydantic 模型，可写一个 `provenance.json` Artifact（含 `{run_id, design_id, design_revision_id, snapshot_hash, design_config_hash, binding_checksum, created_at}`），并在报告里加一个 `provenance: ArtifactRef | None`。代价：多一跳、多一个对象；收益：模型零改动。

**推荐 3.1+3.2**（双写），理由：查询路径不必多一跳，且 manifest 是"可脱离 MySQL 自证"的载体。

---

## 4. 反向追溯：查询算法与有界性

### 4.1 四跳查询

```sql
-- 1) 产物 → run（ArtifactRef 自带 run_id，无需 SQL）
-- 2) run → binding
SELECT design_id, design_revision_id, snapshot_hash, design_config_hash, config_hash, binding_checksum
  FROM platform_run_design_bindings WHERE run_id = ?;
-- 3) revision → design
SELECT d.design_key, d.display_name, r.seq, r.created_by, r.created_at
  FROM platform_design_revisions r
  JOIN platform_designs d ON d.design_id = r.design_id
 WHERE r.design_revision_id = ?;
-- 4) 校验：重算 snapshot_hash（读 manifest）与 binding_checksum
```

四跳全部是主键或唯一键查找，无全表扫描。**这是选择独立 binding 表而非"塞进 request_json"的直接收益**。

### 4.2 反查索引（"哪些 run 用过这个 revision"）

```sql
SELECT run_id, created_at FROM platform_run_design_bindings
 WHERE design_revision_id = ? ORDER BY created_at DESC LIMIT ?;
```

`KEY (design_revision_id, created_at)` 直接支撑。同理 `KEY (design_id, created_at)` 支撑"该设计的所有 run"。

### 4.3 不可追溯时的行为

| 情况 | 行为 |
|---|---|
| 历史 run 无 binding（`legacy`） | API 显式返回 `provenance: null` + `provenance_status: "legacy"`；不得用 head revision 回填 |
| binding 存在但 revision 行缺失 | `provenance_status: "dangling"`，HTTP 仍 200（产物可下载），但 UI 标红且禁止用其结果做 Regression 基线 |
| 校验失败 | `provenance_status: "invalid"`，产物下载仍允许（字节未变），结论不得引用 |

**禁止"猜测"**：不得用 `design` 名字 + 时间最近的 revision 推断来源。这正是需求 §8 "禁止出现无法确定来源版本的正式验证产物"要防的事。

### 4.4 派生文件索引（P2-A 落地）✅

验收口径：**索引可从 manifest 重建**。落地为独立表 `platform_design_files`
（迁移 `phase13_design_file_index`），权威仍是 revision manifest 的 `files[]`。

```sql
platform_design_files (
  design_revision_id CHAR(32)      NOT NULL,   -- 指向 platform_design_revisions
  path               VARCHAR(240)  NOT NULL,
  scope_key          VARCHAR(191)  NOT NULL,
  design_id          CHAR(32)      NOT NULL,
  seq                INT           NOT NULL,
  role               VARCHAR(16)   NOT NULL,   -- source | header
  file_digest        CHAR(71)      NOT NULL,
  size_bytes         INT           NOT NULL,
  artifact_json      TEXT          NOT NULL,   -- ArtifactRef 八字段投影
  created_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (design_revision_id, path),
  KEY platform_design_files_path (design_id, path, seq),
  KEY platform_design_files_digest (design_id, file_digest),
  KEY platform_design_files_scope (scope_key, seq)
)
```

三条硬约束：

1. **同事务写入**：`DesignStore.commit_revision` 在 `INSERT revision` 与推进 head 之间
   写索引；任何索引写失败整事务回滚，不会出现"revision 在、文件查不到"的中间态。
   幂等命中（同 `snapshot_hash`）**不回填**索引——历史缺口由 rebuild 修复；
2. **只派生、可重建**：`DELETE/UPDATE` 只发生在 `app/design/file_index.py`，且只针对
   `platform_design_files`；`platform_design_revisions` 仍然没有 UPDATE/DELETE 路径；
3. **重建即校验**：`DesignIndexService.rebuild` 逐 revision 走 `read_revision`
   （verify-on-read），用 `index_rows()` 重新投影 manifest 并逐字段比较，缺行/多行/
   字段不符整版替换；`dry_run` 只报告不写库。

| 端点 | 语义 | 授权 |
|---|---|---|
| `GET {ws}/designs/{id}/files?path=&digest=&limit=` | 跨 revision 查文件；`path`/`digest` 至少一个（缺 → 422，防全表扫），`total` 为同过滤命中总数 | `READ` |
| `POST {ws}/designs/{id}/files/rebuild` | 巡检/重建；body `{"dry_run": false}`；`items` 只列写前不一致的 revision | `REFINE_RTL` |
| `GET {ws}/designs/{id}/proposals?revision_id=&limit=` | LLM 提案与 revision 的关联结论 | `READ` |

#### 提案关联的判定（`app/design/proposal_link.py`）

关联只走 `binding → run → proposal`；`platform_canvas_proposals.design_id` 是注册设计名，
不是 32hex 设计 ID，禁止当外键。

| 状态 | 条件 |
|---|---|
| `valid` | `proposal.rtl_checksum` 等于该 revision `entry_file` 在索引里的 `file_digest` |
| `dangling` | binding 指向的 revision 不可见或不属于该设计（`revision_missing`） |
| `invalid` | 缺 `rtl_checksum`（`proposal_rtl_missing`）/ 索引缺 entry 行（`index_missing`）/ 摘要不匹配（`proposal_rtl_mismatch`） |
| `legacy` | 预留：run 无 binding。**按设计列出时不会出现**——无法验证归属的提案不参与列表，而不是标一个猜测状态 |

发现不一致只体现在 `provenance_status`：本模块不修改提案行与 revision。

---

## 5. Revision Diff（比较**输入**）

### 5.1 输出结构

```json
{
  "schema_version": 1,
  "a": {"revision_id": "...", "seq": 6, "snapshot_hash": "sha256:aa..", "design_config_hash": "sha256:cc.."},
  "b": {"revision_id": "...", "seq": 7, "snapshot_hash": "sha256:bb..", "design_config_hash": "sha256:dd.."},
  "identical": false,
  "hashes": {"files_digest_equal": false, "design_config_equal": false},
  "files": {
    "added": ["rtl/fifo_full.sv"],
    "removed": [],
    "modified": [{"path": "rtl/fifo.sv", "hunks": ["@@ -12,3 +12,4 @@ ..."]}]
  },
  "structure": {
    "source": "declared",              // declared | tool | unknown
    "modules": {"added": [], "removed": [], "renamed": []},
    "ports": {"added": [{"module": "fifo", "name": "almost_full", "direction": "output", "width": 1}],
              "removed": [], "changed": []},
    "hierarchy": {"added": [], "removed": [], "changed": []}
  },
  "constraints": {"added": [], "removed": [], "changed": [{"name": "fifo_assertions", "digest_a": "...", "digest_b": "..."}]},
  "design_configuration": {"changed": [{"key": "formal.depth", "a": 40, "b": 64}]},
  "diff_digest": "sha256:...(整个响应体的 canonical hash)"
}
```

`diff_digest` 让 Diff 可被 Report/评论引用，也可缓存。

### 5.2 文件 Diff 的规则

| 规则 | 说明 |
|---|---|
| 只比较 UTF-8 文本 | 非 UTF-8（或超大）文件只报 `file_digest` 变化 + `binary: true`，不做行 diff |
| 统一 diff，上下文 ≤3 行 | 与现有 `PatchChange` 的"统一 diff"口径一致（`app/canvas/models.py`，patch 限额 8 文件/64 KiB/256 KiB） |
| 限额 | 建议 ≤32 文件、单文件 diff ≤64 KiB、总量 ≤512 KiB；超出则只返回文件级摘要 + `truncated: true` |
| 路径排序 | 按 `path.casefold()` 升序，保证输出确定性 |
| 不输出绝对路径 | 只有逻辑路径（`logical_path` 规则） |

### 5.3 结构 Diff 的诚实性约束（核心）

需求要求"Module 增删 / Port 变化 / Hierarchy 变化"。现有代码只有两类结构来源：

1. **声明**：`DesignSpec.ports`（经 `get_design_profile` 校验后进入 `DesignProfile.ports`，`registry.py:98`）；用户设计则来自 `draft_json.declared_ports`，两者都落为 revision identity 的 `declared_ports`；
2. **工具**：`ToolTopology`（已批准 parser 输出，`models.py:137-144`），且 `CanvasProjection` 明确规定"没有 parser 时不得产生连线"（`models.py:165-183`）。

因此：

| 情况 | `structure.source` | 允许输出 |
|---|---|---|
| 两个 revision 都带 `declared_ports`（注册设计 / 用户填了 spec） | `declared` | 端口增删改、模块名 |
| 两个 revision 都有 `ToolTopology` 快照 | `tool` | 端口 + 实例 + 连线 + 层次 |
| 只有一边有 | `unknown` | **只输出 hash 差异**，结构段全部 `unverified`，并在响应里给 `reason` |
| 两边都没有 | `unknown` | 同上 |

**禁止用正则/启发式从 RTL 文本猜端口与层次**。需求要的是"可比较"，不是"看起来有 diff"；猜出来的层次一旦写进报表，就成了新的伪造证据。

### 5.4 快照 Hash 比较

`hashes` 段是 Diff 的**权威结论**：

- `snapshot_hash` 相同 → 内容与配置完全相同（`identical: true`），此时不得再输出任何"差异"（即使文本 diff 算法有噪声）；
- `files_digest` 相同但 `design_config_hash` 不同 → 只输出 `design_configuration` 段差异；
- 两者都不同 → 输出全部段落。

这条规则让 Diff 有一个**不可争辩的判据**，而纯文本 diff 只能是辅助展示。

### 5.5 落地状态 ✅（P1-B）

- 契约模型：`app/models/design_diff.py`（`RevisionDiff` 及分段模型）；
- 纯计算：`app/design/diff.py::diff_snapshots`（输入两侧均已 verify-on-read 的
  `RevisionSnapshot`，不读任何 run/报告数据）；
- 路由：`GET {ws}/designs/{id}/revisions/{a}/diff/{b}`（`app/api/v3/diffs.py`），
  两侧 `DesignService.read_revision`，任一字节不符即 5xx 而不是返回残缺 diff。

与草案的三处补充（都属于"如实呈现"，不改变结论口径）：

1. `hashes` 增 `snapshot_equal`，与 `identical` 同源；`a`/`b` 增 `files_digest`、
   `top_module`、`verification_package`，便于不打开 manifest 就能展示身份；
2. `design_configuration` 段增 `parameters` 子段：`parameters` 进 `design_config_hash`
   但不属于 `design_configuration` 对象，单列才能覆盖"只改参数"的差异；
3. 端口按 `name` 建索引比较增删改；集合相同但**顺序**变化时置
   `ports.reordered: true`——`declared_ports` 顺序进 `snapshot_hash`，静默忽略顺序
   会让"hash 不同却没有任何差异段"再现。

结构来源目前只有 `declared` / `unknown` 两种：仓库内没有 `ToolTopology` 的持久化
入口（P2-A 已落地文件索引，但只索引文件，不产出层次/端口拓扑），因此 `hierarchy` 段
恒 `unverified: true` 且为空列表，绝不用正则从 RTL 反推层次。

限额实现：`MAX_DIFF_FILES=32`、单文件 `64 KiB`、总量 `512 KiB`；超出部分不再生成
行 diff，条目保留 `size_bytes`/`file_digest` 并置 `truncated: true`。

---

## 6. Regression Diff（比较**结果**）

### 6.1 两个功能必须分开

| | Revision Diff | Regression Diff |
|---|---|---|
| 比较对象 | 设计**输入** | 执行**结果** |
| 数据源 | revision manifest / blob | `WorkflowReportV2.stages`、`platform_simulation_results`、覆盖率/变异/形式证据 |
| 是否需要 run | 不需要 | 必须 |
| 主要用户问题 | "我改了什么" | "改完变好还是变坏" |
| 结论形式 | 差异集合 | 逐指标 变化/持平/退化 + 可比性判定 |
| 复用对方逻辑 | ❌ 禁止 | ❌ 禁止 |

**混用的典型事故**：用文本 diff 判断"这次是不是同一版本"，或用结果比较反推"设计改了什么"。两者都会在配置变更时给出错误结论。

### 6.2 可比性前置条件

两个 run 的结果只有在下列条件全部满足时才能直接比较：

| 条件 | 依据 | 不满足时 |
|---|---|---|
| `config_hash`（binding 的 run 级）相同 | `canonical({design_config_hash, run_overrides})`（绑定文档 §7） | `comparable: false`, reason=`config_changed` |
| `design_config_hash` 是否相同 | revision 行 | 不同**不是**不可比（跨 revision 回归正是常态），但必须标 `design_changed: true`，并在结论里明示"输入已变" |
| `verification_digest` 相同 | `DependencyManifest`（`services.py:344`） | `comparable: false`, reason=`verification_changed` |
| `environment.complete` 且 `comparison_payload()` 相同 | `EnvironmentIdentity`（`dependencies.py:72-123`）；manifest 复用判定已用同一条件（`services.py:339-345`） | `comparable: false`, reason=`environment_unknown` |
| `verification_package` 相同 | `services.py:504-506` | `comparable: false`, reason=`package_changed` |
| 阶段集合一致 | `stage` 名 + `attempt` | 缺阶段标 `missing`，不判退化 |

**注意**：v2 API 路径下 `environment` 恒 `unknown`（审计 §3.4），因此**按当前实现，绝大多数 v2 run 之间的 Regression 都只能是 `comparable: false`**。这是必须如实呈现的现状，不能在 UI 上假装可比。

**`snapshot_hash` 不同不是不可比的理由**：跨 revision 回归的目的正是看输入变化后的结果差异；若两者 `snapshot_hash` 也相同，那是"同版本重跑"，应直接提示"无设计变化"而不是算退化。

### 6.3 逐指标比较

| 指标 | 来源 | 退化判定 |
|---|---|---|
| 阶段结论 | `WorkflowReportV2.final_stages()`（取每阶段最大 attempt，`schemas.py:795-800`） | PENDING→FAILED 不算退化（未执行）；PASSED→FAILED 算退化 |
| 仿真计数 | `StageResultV2.simulation`（`passed` + 计数） | tests/failures 变化需同时报 |
| 覆盖率 | 覆盖率报告 Artifact（工具生成） | 只比同一 policy 下的百分比；policy 变即 `comparable: false` |
| 变异得分 | `MutationEvidence` | 同上 |
| 形式结论 | `sby` status（`prove` 不得降级为 `bmc` 后仍报通过，红线 8/9） | 深度/引擎变化 → `comparable: false` |
| 工具缺失 | `NOT_INSTALLED` / `BLOCKED` / `UNSUPPORTED` | **不算退化**，标 `inconclusive` |

红线提醒：形式 PASS 不得替代仿真 PASS（`AGENTS.md` 红线 9）。Regression 报表里两类证据必须分列，且"整体通过"只能由真实 `results.xml` 支撑。

### 6.4 现有可复用构件

| 构件 | 能复用什么 | 局限 |
|---|---|---|
| `app/workflow/v2/regression.py`（`RegressionPlanV2`/`RegressionBaselineV2`/`RegressionCaseV2`） | 批量用例组织、golden 候选的 Artifact 化 | 是"跑批"而不是"跨 run 比较结果" |
| `app/regression/service.py`（`RegressionCase`/`run_regression`） | 旧版执行入口 | 无 revision 概念 |
| `platform_simulation_results`（审计 §1.2） | 仿真结果的跨 run 检索维度 | 无 `config_hash` 列 |
| `runs/regression.db` | 本地回归结果 | 非权威，不应作为对外结论来源 |

**建议**：Regression Diff 不新建执行引擎，只做"读两份已归档证据 + 判定可比性 + 计算差异"。执行仍走现有 run/job 链。

### 6.5 落地状态 ✅（P1-B）

- 契约模型：`app/models/regression_diff.py`（`RunSide`/`StageMetric`/`StageDiff`/
  `RegressionDiff`）；
- 纯计算：`app/regression/diff.py::compare_evidence`，输入是两侧已抽出的
  ``RunEvidence``（binding + 归档报告 + 依赖清单），**不接收任何 revision/manifest
  参数**——这是"两个端点互不复用结果数据"的实现约束；
- 路由：`GET {ws}/regression/diff?base=&compare=&attempt_base=&attempt_compare=`
  （`app/api/v3/diffs.py`）——路径在 `regression` 命名空间下，与
  `designs/{id}/revisions/{a}/diff/{b}` 不共享处理器、不共享响应模型。

证据来源与降级口径：

| 事实 | 读取位置 | 缺失时 |
|---|---|---|
| run → binding | `platform_run_design_bindings`（`BindingStore.get`） | `provenance_status: legacy`，`reasons` 加 `provenance_missing`，不推断 revision |
| 归档报告 | `ScopedArtifactStore` 中 `*_v2_report`（与 Canvas 同一 loader） | 404「该 run 没有已归档报告」 |
| 依赖清单 | `report.dependency_manifest` 指向的 `DependencyManifest` | `verification_digest: null`，`reasons` 加 `verification_unknown` |

结论口径：`comparable=false` 时 `overall` 恒 `inconclusive`，不产生提升/退化；
`overall` 只看 `visible`/`hidden` 两个仿真阶段，`coverage`/`mutation`/`formal` 只在
`stages` 里逐条呈现（形式 PASS 不能顶替仿真 PASS，红线 9）。`PENDING`/`BLOCKED`/
`NOT_INSTALLED`/`UNSUPPORTED` 等一律 `inconclusive`，不算退化。

---

## 7. 事件、日志、波形的归属

| 证据 | 现有归属 | 加入 revision 身份的方式 |
|---|---|---|
| `platform_run_events`（11 种 kind，`app/events/store.py:29-43`） | 按 `run_id` + `seq` 单调（游标表） | **不新增事件类型**（`EVENT_KINDS` 是硬编码 frozenset，新增需改代码 + 前端订阅）；在 `job_queued` 的 payload 里带 `design_revision_id`/`snapshot_hash` 即可 |
| `platform_executions` | 容器/argv/状态 | 容器标签加 `cda.snapshot_hash`（见 binding 文档 §5.2） |
| 执行日志 | 宿主磁盘 `CDA_JOB_LOG_ROOT/execution-logs`（审计 §4.6），不进 MinIO | 日志引用 `log_ref` 已随 execution 落库；rev 身份从 execution → job → binding 推出 |
| 波形 `vcd` | RTL 仿真产物 Artifact | `WorkflowReportV2.stages[].artifacts` 已含引用；补 report 顶层 rev 字段即可 |

---

## 8. 验收断言

1. 任取 revision v7 的一个 netlist 产物：`artifact → run → binding → revision → design` 四跳全部命中，且 `snapshot_hash` 与重算一致。
2. 删除/篡改 binding 后，产物仍可下载但 `provenance_status` 变 `invalid`，Regression 拒绝以其为基线。
3. 历史（无 binding）run 的 `provenance` 恒为 `null`，不被推断。
4. 两个 revision 的 `snapshot_hash` 相同 → `identical: true` 且不含任何差异段（即使换行符不同也应判定为不同 hash，不能"文本 diff 说没差别"）。
5. 结构 diff 在无 spec/无 parser 时返回 `source: "unknown"` 且不含猜测的端口列表。
6. `diff_digest` 对同一对 revision 稳定（两次调用一致）。
7. Regression 在两个 run 的 `environment.complete=false` 时返回 `comparable: false`，且不产生"提升/退化"结论。
8. 形式 `prove` PASS 与仿真 `FAILED` 并存时，整体结论是失败，报表分列两类证据。

---

## 9. 与页面职责的对应

| 页面 | 用哪个 Diff/查询 | 禁止 |
|---|---|---|
| Overview | 最近 run + 其 `provenance_status` + head revision | 不展示未校验的"最新权威结果" |
| Canvas | Revision 列表与提交入口 | 不展示 Regression 指标 |
| Runs | Run 列表（含 revision seq、snapshot 前 8 位） | 不用名字+"时间最近"推断版本 |
| Execution Explorer | `execution → job → binding` 链 | 不展示与本次 binding 无关的证据 |
| Results / Artifacts | 产物清单 + `provenance` 块 + 下载 | 不在缺失时用 head 回填 |
| Regression | Regression Diff（结果）+ 可比性判定 | 不展示 Revision Diff 的文件差异 |
