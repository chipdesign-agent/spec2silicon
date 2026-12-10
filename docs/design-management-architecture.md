# Design Management & RTL-to-Run Lifecycle — 架构总纲

> 性质：**架构设计 + 只读审计**。本文与配套 5 份文档未修改任何业务代码、数据库结构、迁移、API 契约或前端；所有"新增表/新增字段/新增端点"均为 🔮 建议，落地前必须按 `AGENTS.md` 的迁移流程（`Migration(name, statements)` + checksum + `schema-apply`）单独获批。
>
> 阅读顺序：本文（总纲与实体裁决）→ `design-revision-and-snapshot-design.md`（快照与哈希）→ `canvas-persistence-design.md`（草稿与提交）→ `design-to-run-workflow.md`（New Run 流程）→ `run-design-binding-design.md`（绑定与执行期校验）→ `design-provenance-and-revision-diff.md`（追溯与比较）。
>
> 标记约定沿用 [`execution-evidence-audit.md`](./execution-evidence-audit.md) 第 0 节：✅ 已核实事实（附文件/符号）、⚠️ 未验证、🔮 建议。
>
> 本文不重复 `execution-evidence-audit.md` 已有内容，只在需要时交叉引用（记为"审计 §x.y"）。

---

## 1. 结论摘要

| # | 结论 | 依据 |
|---|---|---|
| C1 | 当前**不存在** Design / DesignRevision / DesignSnapshot / RunDesignBinding 任何服务端实体。设计身份只有两个来源：注册表 `DesignProfile`（仓库内文件）与 `platform_runs.design`（一个 `VARCHAR(128)` 的名字）。 | ✅ 审计 §1.2、§1.3；`app/workflow/v2/registry.py:84`；`app/persistence/platform_db.py:663` |
| C2 | Canvas 现有语义是"从已归档报告**反向投影**"，不是编辑器：`CanvasView` / `RunSnapshot` / `NodeAnchor` 全部由服务端在读取 run 时重建。 | ✅ `app/canvas/models.py:266`、`app/api/v3/canvas.py:94` |
| C3 | RTL 编辑状态只存在于浏览器：块图草稿在 IndexedDB `cda-rtl-canvas`/`drafts`，RTL 文本草稿在 localStorage `cda.new-run-draft.v1`。服务端没有任何设计字节。 | ✅ `web/src/lib/blockdiagram/drafts.ts:18-22`、`web/src/lib/runDraft.ts:4`、`web/src/pages/BlocksPage.tsx:4` |
| C4 | Run 的输入有两条路径，**都不是不可变设计版本**：(a) `rtl=null` → 执行时从仓库工作树读取注册 golden（`read_repository_file`）；(b) 客户端内联 `inline` ≤64 KiB 或 `bundle`（≤32 文件 / 单文件 1 MiB / 总 8 MiB）。 | ✅ `app/workflow/v2/nodes.py:148-156`、`app/tools/eda/rtl_bundle.py:106-128`、`app/api/v2/schemas.py:51-96` |
| C5 | `platform_runs.request_json` 是唯一"输入留档"，但它是 **run 级自由 JSON**，不是内容寻址快照：`registered` 分支只留 `{"kind":"registered"}`，没有任何字节或 SHA-256。 | ✅ `app/api/v2/service.py:278-285`、`app/api/v2/schemas.py:63` |
| C6 | 需求列出的 8 个候选实体可直接映射为 **3 张新表 + 2 类内容寻址对象**，其余 5 个应复用现有机制或不建表（见 §4）。此前被否决的 `projects/project_files/file_versions/snapshots` 草案的前提（"输入不复用"）已被本需求推翻，但不能原样复活。 | ✅ `docs/mysql-schema-draft.md:1-10` |
| C7 | 不变量 1（Run 绑定唯一 Revision）**无法只靠新增表保证**：必须同时改三条路径——v2 提交入口、企业作业 `request_json`、Worker 执行前校验；否则新增表只是旁路记录。 | ✅ `app/api/v2/service.py:286`、`app/scheduling/commands.py:90-107`、`app/api/v3/execution.py:110-125` |

**一句话立场**：Design Revision 是**产品级不可变输入**，`artifacts` 是**run 作用域产物索引**，两者语义不同、不能合并；但字节层必须共用同一套 `ArtifactStore` + MinIO，绝不能为 Revision 再造一套存储。

---

## 2. 现状审计：Design Domain Inventory ✅

### 2.1 需求术语 ↔ 现有代码符号

| 需求术语 | 最接近的现有符号 | 位置 | 差距 |
|---|---|---|---|
| DesignProject | `platform_projects` + `platform_workspaces` | `platform_db.py:68-88` | 现有是"租户→项目→工作区"三级作用域，无设计集合概念；`platform_projects` 只有 `display_name` |
| Design | `DesignId`（名字）、`DesignProfile`（契约）、`platform_runs.design`（名字） | `registry.py:84`、`workflow/v2/contracts.py`、`platform_db.py:665` | 无实体、无生命周期、无归属；注册设计来自仓库文件而非数据库 |
| DesignRevision | 无 | — | 完全缺失 |
| DesignFile | `SourceText` / `BundleFile` / `ArtifactRef` | `app/models/rtl_bundle.py:44,118` | 单文件身份已具备（path+role+checksum+size），但只活在一次 run 的 bundle 里 |
| DesignSnapshot | `RTLBundle`（是快照的子集）+ `text_bundle_digest` | `rtl_bundle.py:140-184` | 缺 constraints / sim-synth-formal 配置 / toolchain profile / 创建者时间 |
| DesignConstraint | `DesignProfile.assertions` + 各包 `spec.yaml` | `registry.py:105` | 仅注册设计有；用户设计的约束无处安放 |
| DesignConfiguration | `WorkflowOptionsV2`、`DesignProfile.parameter_values`、`V2RunRequest.execution_target` | `workflow/v2/schemas.py`、`api/v2/schemas.py:99-108` | 配置随 run 请求走，不随设计走 |
| RunDesignBinding | 隐式：`platform_runs.request_json` + `report.rtl_bundle` | `service.py:282`、`workflow/v2/schemas.py:769-788` | 无独立记录、无可查询性、无强制校验 |

### 2.2 现有可复用的构件 ✅

| 构件 | 能力 | 复用方式 | 位置 |
|---|---|---|---|
| `RTLBundle.identity()` / `digest` | canonical JSON（`sort_keys` + 紧凑分隔符 + `ensure_ascii=False`）→ `sha256:` | **直接作为 Snapshot Hash 算法基线**，只扩展 identity 字段 | `rtl_bundle.py:166-184` |
| `text_bundle_digest` | 与上同源，可对任意 dict 求哈希 | 复用于 `files_digest` / `snapshot_hash` / `design_config_hash` / `config_hash` / `binding_checksum` / draft checksum（算法口径见 §5.5） | `rtl_bundle.py:181` |
| `logical_path` + `_check_layout` | 路径安全（禁 `..`/绝对路径/保留名/大小写碰撞/文件目录同名） | Revision 文件树校验**必须**复用，不得另写一套 | `rtl_bundle.py:22-89` |
| `BundleTextInput` / `SourceText` | 多文件提交契约 + 限额（32 / 1 MiB / 8 MiB） | 作为"提交 Revision"的入口类型；限额即 Revision 限额 | `rtl_bundle.py:92-115` |
| `store_bundle` / `read_bundle` / `materialize_bundle` | 逐文件 `put_text` → `BundleFile`；`xb` 独占写入 + 内容冲突即 `ArtifactIntegrityError` | Revision 落盘与执行期物化**直接复用** | `app/tools/eda/rtl_bundle.py:79-205` |
| `store_registered_bundle` | 从仓库相对路径生成 bundle（保持显式 source 顺序） | 注册设计 → 合成 Revision 的唯一通道 | `rtl_bundle.py:106-128` |
| `ArtifactStore.put_bytes/put_text` | 版本原子分配、幂等登记、`meta.json` 双写 MinIO | Revision 字节与 manifest 的载体 | 审计 §5 |
| `platform_canvas_proposals` | 已含 `design_id` / `bundle_digest` / `rtl_checksum` / `base_run_id` 列 | 保留为"AI 提案"，**不**改造成 draft 或 revision | `platform_db.py`（canvas 段）、`app/canvas/store.py:64-89` |
| `ResourceScope` | 三级作用域 + `executable` 只允许工作区级 | Design 归属与授权模型直接复用 | `app/security/scope.py:85-164` |
| `WorkflowReportV2` | 已记录 `design` / `specification` / `rtl` / `rtl_bundle` / `parameters` / `verification_package` / `resumed_from` | Provenance 链的**下游锚点**已存在，只缺上游 revision 身份 | `workflow/v2/schemas.py:769-788` |

### 2.3 现有但语义不符、不得直接改名的构件 ⚠️

| 构件 | 实际语义 | 为什么不能直接当 DesignRevision |
|---|---|---|
| `platform_runs.design` | run 提交时的设计**名字**（`DesignId` 正则） | 同名的两次 run 可以是完全不同的 RTL；无哈希、无归属、无不可变保证 |
| `platform_runs.request_json` | 提交请求原样落库（含 `inline`/`bundle` 的源码正文） | ①`registered` 分支不含字节；②非内容寻址；③随 API 契约演进而失效（`V2RunRequest.model_validate` 失败即 `request=None`，见 `service.py:645-650`） |
| `platform_jobs.request_json` | 企业链路的**批准命令负载**（`command/stage/argv/params/workdir/mounts`），无 design 字段 | 语义是"跑哪条白名单命令"，连设计名都没有；`base_run_id` 可为 NULL |
| `RunSnapshot`（canvas） | 服务端从**已归档报告**重建的只读视图 | 方向相反：它是 run 的产物投影，不能作为 run 的输入 |
| `CanvasDoc` / `DesignGraph` | 浏览器内的两种图模型（`schema:2` blocks/nets；`DesignGraph` v1 modules/ports/nets） | 纯展示/编辑模型，无字节、无服务端身份；两套并存本身就是待收敛项 |

### 2.4 缺失实体清单 ⚠️

`DesignRevision`、`DesignSnapshot`（作为可寻址对象）、`RunDesignBinding`、`DesignConfiguration`（作为设计侧配置）、`DesignConstraint`（用户设计）、Draft 服务端副本、Revision 历史查询与比较、Revision 恢复入口。全部无实现，`git grep` 无对应表/端点/模型。

---

## 3. 目标领域模型 🔮

### 3.1 聚合与边界

```
租户 tenant
└── 项目 project                ← 复用 platform_projects（只补 display_name 之外的元数据时另议）
    └── 工作区 workspace        ← 复用 platform_workspaces（owner_subject / visibility 已存在）
        ├── Design（新聚合根）   ← platform_designs
        │   ├── Draft（可变）    ← platform_designs.draft_json + draft_version（乐观锁）
        │   └── Revision（不可变，只增）
        │       ├── Snapshot manifest（对象，内容寻址）
        │       └── Files（对象，内容寻址）
        └── Run（现为 platform_runs）
            └── RunDesignBinding（只插不改）← platform_run_design_bindings
```

**关键裁决：Design 是工作区级资源。** 理由：`ResourceScope.executable` 只在工作区级为真（`scope.py:159-163`），`platform_canvas_proposals` 的写入也强制工作区级作用域（`app/canvas/store.py:138`）。把 Design 放到项目级会立刻产生"谁能跑"的授权分叉。

### 3.2 生命周期与状态机

| 实体 | 状态 | 允许的迁移 | 禁止 |
|---|---|---|---|
| Design | `active` / `archived` | active ⇄ archived | 物理删除（归档即只读） |
| Draft | `empty` / `dirty` / `saved` / `conflict` | 任意 → saved；saved → dirty；乐观锁失败 → conflict | 覆盖他人 draft（必须带 `draft_version`） |
| Revision | `sealed`（唯一状态） | 无 | UPDATE / DELETE；重新提交同内容 → 返回既有 revision（幂等），不新建行 |
| RunDesignBinding | `sealed` | 无 | 修改；重跑必须新建 binding |
| Run | 沿用 `platform_runs.status` + `JobState` | 见审计 §1.5 | 执行期改读最新 revision |

### 3.3 Design 与注册设计的关系（必须现在决定）

现有 8+ 个注册设计（`fifo`/`apb`/`uart`/…）没有也不该有 `platform_designs` 行——它们的权威是仓库文件 + `spec.yaml` 校验和（`DesignProfile.spec_checksum`）。但不变量 1 要求"每个 Run 都绑定唯一 Revision"，因此必须给注册设计一个**确定性合成 Revision**。

| 方案 | 做法 | 优点 | 代价 | 结论 |
|---|---|---|---|---|
| A | 只有用户设计强制 binding；注册设计允许"无 binding" | 零迁移 | 直接违反"禁止出现无法确定来源版本的正式验证产物" | ❌ |
| B | 首次需要时**惰性**生成 `source='registry'` 的 Design 行 + Revision 行（`design_key='registry:<name>'`），identity 取自 `spec_checksum + golden_sources 各文件 sha256 + parameter_values + verification_package` | 闭环统一、可追溯、无需回填历史 | run 创建路径多一次幂等 upsert；profile 变更会产生新 revision（这正是期望行为） | ✅ 推荐 |

方案 B 的确定性要求：同一 `(design, verification_package, parameters, profile 文件内容)` 必须得到同一 `snapshot_hash`；`created_at`/`created_by` **不进** identity（见 `design-revision-and-snapshot-design.md` §2.3）。

---

## 4. 实体裁决表（回应"不得未经审计直接新增重复实体"）

| 候选实体 | 裁决 | 载体 | 理由 |
|---|---|---|---|
| `DesignProject` | **不新建** | `platform_projects` + `platform_workspaces` | 已存在且带 PK/授权语义；再造一层只会产生两套成员关系 |
| `Design` | **新建** | `platform_designs` | 现有无任何实体承载"用户自己的设计"；`platform_runs.design` 只是字符串 |
| `DesignRevision` | **新建** | `platform_design_revisions` | 必须可查询、可唯一约束、可被 binding 引用 |
| `DesignFile` | **不建表** | Revision manifest 内的 `files[]`（对象）+ 可选派生索引 | 逐文件行等于把 manifest 复制成 N 行，且必须与 manifest 保持一致；跨 revision 文件检索是 P2 需求 |
| `DesignSnapshot` | **不建表** | 内容寻址对象 `<snapshot_hash>.json` + 同内容寻址的 blob | `snapshot_id ≡ snapshot_hash`，表只会成为第二权威；删除能力当前不存在（审计 §2.x：MinIO 后端无单对象删除），因此也无需 refcount 表 |
| `DesignConstraint` | **不建表** | 快照 `constraints[]`（`name`/`kind`/`digest`）；约束正文的 `ArtifactRef` 只作 manifest 元数据，**不进哈希** | 约束没有独立生命周期，只有"属于哪个 revision"；把 ArtifactRef 放进 identity 会让"同内容重传"产生新哈希（快照文档 §2.5） |
| `DesignConfiguration` | **不建表** | 快照 `design_configuration{}`（设计级）+ binding 的 `config_hash`（run 级）；revision 行只留 `design_config_hash` 作索引投影 | 同上；两级配置的分界线见 §5.5，`WorkflowOptionsV2` 按层级拆开序列化 |
| `RunDesignBinding` | **新建** | `platform_run_design_bindings`（PK `run_id`） | 必须可"按 revision 反查 run"、必须在执行前被 Worker 校验；塞进 `request_json` 无法约束、无法索引 |
| `DesignFileIndex` | **新建（派生）** | `platform_design_files`（PK `(design_revision_id, path)`） | P2-A：「按 path / 摘要跨 revision 查 blob」无法靠扫描 manifest 正文实现；权威仍是 manifest `files[]`，本表可整表删除后重建 |

**净新增：4 张表 + 3 条迁移（`phase13_design_management` / `phase13_run_design_bindings` / `phase13_design_file_index`）+ 2 类对象（快照 manifest、快照 blob，均内容寻址并复用现有桶与 key 规则）。**

### 4.1 四张建议表的字段草案 🔮

> 命名与列风格对齐现有 DDL（`VARCHAR(...)` + `DATETIME(6)` + `ENGINE=InnoDB ... utf8mb4_bin`，无外键——审计 §1.7）。`platform_designs` 沿用 `scope_key/tenant_id/project_id/workspace_id/owner_subject` 五元组（与 `platform_canvas_proposals` 一致）；revision 行只留 `scope_key`，作用域五元组以设计行为准，避免同一作用域存两份。

```sql
-- 建议名：phase13_design_management（Migration 条目，单条追加，不改既有 DDL）
-- 注：AGENTS.md 的 Phase 8 是覆盖率/变异，设计管理落在执行记录的「阶段十三」，
-- 迁移名以代码 PLATFORM_MIGRATIONS 为准，改名会破坏 checksum 校验。
platform_designs (
  design_id        CHAR(32)      NOT NULL,           -- uuid4().hex
  scope_key        VARCHAR(191)  NOT NULL,
  tenant_id        VARCHAR(64)   NOT NULL,
  project_id       VARCHAR(64)   NOT NULL,
  workspace_id     VARCHAR(64)   NOT NULL,
  owner_subject    VARCHAR(191)  NOT NULL,
  design_key       VARCHAR(160)  NOT NULL,           -- 用户设计=名字；注册设计='registry:<name>'
  source           VARCHAR(16)   NOT NULL,           -- 'user' | 'registry'
  status           VARCHAR(16)   NOT NULL,           -- 'active' | 'archived'
  display_name     VARCHAR(200)  NOT NULL,
  top_module       VARCHAR(128)  NOT NULL,
  head_revision_id CHAR(32)      NULL,               -- 只指向 sealed revision
  head_seq         INT           NOT NULL DEFAULT 0,
  draft_json       MEDIUMTEXT    NULL,               -- 草稿正文；裁决见 canvas-persistence-design.md §3.1
  draft_checksum   CHAR(71)      NULL,
  draft_version    INT           NOT NULL DEFAULT 0, -- 乐观锁
  draft_updated_by VARCHAR(191)  NULL,
  draft_updated_at DATETIME(6)   NULL,
  created_by       VARCHAR(191)  NOT NULL,
  created_at       DATETIME(6)   NOT NULL,
  updated_at       DATETIME(6)   NOT NULL,
  archived_at      DATETIME(6)   NULL,
  PRIMARY KEY (design_id),
  UNIQUE KEY platform_designs_key (scope_key, design_key),
  KEY platform_designs_recent (scope_key, updated_at)
)

platform_design_revisions (
  design_revision_id CHAR(32)      NOT NULL,
  scope_key          VARCHAR(191)  NOT NULL,
  design_id          CHAR(32)      NOT NULL,
  seq                INT           NOT NULL,          -- 1,2,3... 单调
  parent_revision_id CHAR(32)      NULL,              -- 线性历史；恢复也走这里
  snapshot_hash      CHAR(71)      NOT NULL,          -- sha256:<64hex>
  files_digest       CHAR(71)      NOT NULL,          -- 只覆盖 files[] 四字段（§5.5）
  manifest_ref_json  TEXT          NOT NULL,          -- ArtifactRef（快照 manifest）
  design_config_hash CHAR(71)      NOT NULL,          -- 设计级配置摘要；不含 run 级覆盖
  entry_file         VARCHAR(240)  NOT NULL,
  top_module         VARCHAR(128)  NOT NULL,
  verification_package VARCHAR(32) NOT NULL,          -- 索引投影，详情以 manifest 为准
  file_count         INT           NOT NULL,
  total_bytes        BIGINT        NOT NULL,
  message            VARCHAR(500)  NOT NULL DEFAULT '',
  created_by         VARCHAR(191)  NOT NULL,
  created_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (design_revision_id),
  UNIQUE KEY platform_revisions_seq (design_id, seq),
  UNIQUE KEY platform_revisions_snapshot (design_id, snapshot_hash)
)

platform_run_design_bindings (
  run_id             VARCHAR(64)   NOT NULL,
  scope_key          VARCHAR(191)  NOT NULL,
  design_id          CHAR(32)      NOT NULL,
  design_revision_id CHAR(32)      NOT NULL,
  snapshot_hash      CHAR(71)      NOT NULL,          -- 即逻辑上的 snapshot_id，不设第二列
  design_config_hash CHAR(71)      NOT NULL,          -- 从 revision 复制，便于绑定表独立自证
  manifest_ref_json  TEXT          NOT NULL,
  entry_file         VARCHAR(240)  NOT NULL,
  top_module         VARCHAR(128)  NOT NULL,
  inputs_json        MEDIUMTEXT    NOT NULL,          -- [{path,role,file_digest,artifact(八字段投影)}]
  run_overrides_json MEDIUMTEXT    NOT NULL,          -- RunConfigOverrides.payload() 规范形式；checksum 覆盖它，不落库则 Worker 无法复算
  toolchain_json     TEXT          NOT NULL,          -- run_overrides.toolchain 的查询投影，非第二权威
  config_hash        CHAR(71)      NOT NULL,          -- run 级：canonical({design_config_hash, run_overrides})
  binding_checksum   CHAR(71)      NOT NULL,          -- canonical hash(全部绑定字段)
  created_by         VARCHAR(191)  NOT NULL,
  created_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (run_id),
  KEY platform_bindings_revision (design_revision_id, created_at),
  KEY platform_bindings_design (design_id, created_at),
  KEY platform_bindings_scope (scope_key, created_at)
)

-- P2-A 追加：派生文件索引（迁移 phase13_design_file_index）。
-- 权威是 revision manifest 的 files[]：本表可被 rebuild 覆盖/删除重建，
-- 任何写路径都不得由本表反推 manifest 或 revision 行。
platform_design_files (
  design_revision_id CHAR(32)      NOT NULL,
  path               VARCHAR(240)  NOT NULL,          -- logical_path 规范化后的相对路径
  scope_key          VARCHAR(191)  NOT NULL,
  design_id          CHAR(32)      NOT NULL,
  seq                INT           NOT NULL,          -- 冗余 revision.seq，便于"最新版本优先"排序
  role               VARCHAR(16)   NOT NULL,          -- 'source' | 'header'
  file_digest        CHAR(71)      NOT NULL,          -- sha256:<64hex>；等于该文件 ArtifactRef.checksum
  size_bytes         INT           NOT NULL,
  artifact_json      TEXT          NOT NULL,          -- ArtifactRef 八字段投影，供下载/复验定位
  created_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (design_revision_id, path),
  KEY platform_design_files_path (design_id, path, seq),
  KEY platform_design_files_digest (design_id, file_digest),
  KEY platform_design_files_scope (scope_key, seq)
)
```

`platform_design_files` 的三条硬约束（详见 `design-provenance-and-revision-diff.md` §4.4）：

1. **同事务写入**：`DesignStore.commit_revision` 在 INSERT revision 之后、UPDATE head 之前写入索引行，任一行失败整事务回滚（不会出现"revision 落地但索引缺行"）；
2. **只派生、可重建**：行数与 `file_count` 必须相等，`file_digest`/`size_bytes` 必须等于 manifest 投影；`rebuild` 分页遍历 revision（verify-on-read）后按 revision 覆盖本表行（DELETE 本 revision 行 + INSERT），缺失行与字段不符一律修正，`dry_run` 只报告不写库；
3. **幂等提交不回填**：同一 `snapshot_hash` 命中时直接返回旧 revision，不去补写历史索引缺口——历史缺口统一由 `rebuild` 修复，避免幂等路径产生写操作。

**为什么不给 `platform_runs` 加列**：`platform_runs` 是 v2 运行记录的物化视图（审计 §1.3、`docs/decisions.md:323-328`），`ALTER TABLE` 会改动既有迁移的 checksum 语义边界；独立表还能承载"一个 revision → N 个 run"的反查索引而无需扫 run 表。若坚持单表，至少要把 `snapshot_hash` 与 `revision_id` 做成 `NOT NULL`，否则不变量 1 仍然靠约定。

### 4.2 不建表的两个"诱人但错误"选项

| 选项 | 为什么不选 |
|---|---|
| 复用 `artifacts` 表存 Revision（`run_id` 填 `design:<id>`） | `artifacts` 的 PK 是 `(run_id, name, version)`，语义是"某次 run 的产物"，`run_id` 会被 `rebuild_index`、`ScopedArtifactStore`、导出包、前端下载路径共同消费（审计 §5、`app/storage/scoped.py`）。把设计塞进去会让"run 产物清单"混入设计输入，破坏 `manifest()` 语义，也让 run 删除/清理逻辑误伤设计 |
| 复活 `docs/mysql-schema-draft.md` 的 `project_files`/`file_versions`/`snapshots` | 该草案的核心是"可变文件树 + current 指针 + 乐观锁 + 软删除唯一键"，服务于"用户手改源文件再打快照"；本需求要的是"提交即冻结、内容寻址、不可回溯修改"，语义相反。可借用的只有其中已被证明正确的结论（复合外键取舍、软删除唯一键写法、GC 反连接思路） |

---

## 5. 四类文件与四层状态（贯穿全链的区分）

| 层 | 权威位置 | 身份 | 可变性 | 允许谁改 |
|---|---|---|---|---|
| L1 Canvas 实时编辑态 | 浏览器内存（`useBlockEditor` 的 `docRef`） | 无 | 每个操作都变 | 用户 |
| L2 Draft | 浏览器 IndexedDB（`cda-rtl-canvas`/`drafts`）**+** 建议的服务端副本（`platform_designs.draft_json`） | `draft_version` + `draft_checksum` | 可覆盖（带版本） | 用户；多标签页需冲突检测 |
| L3 Design Revision Files | MinIO 内容寻址 blob + revision manifest | `snapshot_hash` + 逐文件 `sha256` | 不可变 | 无（只能新建 revision） |
| L4 Run Input Artifacts | 建议：直接引用 L3 的同一批 ArtifactRef（`run_id` 为保留命名空间 `design-<design_id>`，不复制字节） | `ArtifactRef`（八字段投影后的哈希，见快照文档 §2.5） | 不可变 | 无 |

**L4 的关键取舍**：现行 `store_bundle` 把每个候选 RTL 写进**本次 run** 的命名空间（`rtl_bundle_<digest>_<i>`，`rtl_bundle.py:79-103`）。若 Revision 已把同内容写入其命名空间，run 再复制一份会产生相同字节、不同 `run_id` 的两份对象。两个选项：

1. **引用同一批对象**（推荐）：binding 的 `inputs_json` 直接存 revision 的 `ArtifactRef`。代价：`ScopedArtifactStore.manifest()` 按 `base_run_id` 前缀列举时看不到这些输入，需要 binding 作为额外读取源（审计 §5 已指出 `manifest()` 不回退扫描）。
2. ~~复制进 run 命名空间（兼容现状）~~ **不采用**：`copy_bundle(store, run_id, bundle)` 虽已实现（`rtl_bundle.py:136-143`），但字节重复、MinIO 用量翻倍；更关键的是同一 revision 的两个 run 会得到 `run_id` 不同的 ArtifactRef，`RTLBundle.consistent` 的"同一候选 run"校验（`rtl_bundle.py:154-155`）与不变量 4 的"`inputs_json` 逐字节相同"都会失效。

推荐 1，但要求 `ArtifactStore.read_bytes(ref)` 允许跨命名空间读取（它本来就按 `ref.relative_path` 读，无 run 校验；约束应在授权层做，不在存储层伪造）。

### 5.5 哈希与配置基线（单一权威定义）🔑

> 编号说明：`5.5` 单独编号是为了稳定跨文档引用；本节之前的四层状态表（L1–L4）即 §5 主体，不再拆分子节。

后续所有文档、代码与测试**只能引用本节**，不得各自另立口径；任何调整先改本节，再同步其余 5 份文档。

| 名称 | 输入 | 存放位置 | 变化意味着 |
|---|---|---|---|
| `file_digest` | 单文件 UTF-8 字节 | manifest `files[]`、binding `inputs[]` | 该文件内容变了 |
| `files_digest` | `files[]` 的 `{path, role, size_bytes, file_digest}`，按 `path.casefold()` 升序 | revision 行、manifest | 文件集合或内容变了（配置未变） |
| `snapshot_hash` | 完整 identity（快照文档 §2.2） | revision 行、manifest、binding | 出现了一个**不同的设计版本** |
| `design_config_hash` | `{parameters, design_configuration{verification_package, synthesis, formal}}` | revision 行、binding | 设计级配置变了（**必然也是新 revision**） |
| `config_hash`（run 级） | `{design_config_hash, run_overrides}` | binding 行 | 同 revision 换了跑法（**新 run，不是新 revision**） |

全部用同一个 canonical JSON：

```python
json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
```

**两级配置的分界线（对需求 §4 与 §5 的裁决）**：

- **设计级（进 `snapshot_hash`）**：文件树、`top_module`、`entry_file`、`include_dirs`、`compile_order`、`parameters`、`declared_ports`、`constraints[]`、`design_configuration`。需求 §4「Revision 固定 sim/synth/formal 配置」落在这里：`verification_package`、`synthesis{target, clock_period_ns}`、`formal{mode, depth, tasks}`。
- **运行级（只进 `config_hash`，绝不影响 `snapshot_hash`）**：`simulation{seed, timeout_s, waves, coverage, assertions, testbench}`、`enabled_eda_stages`、`execution_target` / `toolchain`、`resource_profile`、`llm_mode`。需求 §5「同一 Revision 可用不同验证流程与工具链」落在这里。
- **不参与任何哈希**：`created_*`、`message`、`ArtifactRef` 的 `created_at/phase/duplicate_of`、代码常量 `limits`、工具健康状态与更新时间。

`verification_package` 归**设计级**是刻意的：它决定用哪套 reference model / 测试集 / 断言集，换包等于换验证契约，因此必须产生新 Revision（也就必然是新 Run）。这与现有约束「换包必须新建完整 run」（`services.py:504-506`）方向一致，只是把约束前移到 Revision 层。

`execution_target` / `toolchain` 归**运行级**同样刻意：工具版本属于环境事实，不属于设计；若放进 `snapshot_hash`，换台机器就会凭空产生新设计版本，且 `platform_tool_bindings` 的健康探测会让历史哈希漂移。

---

## 6. 十条不变量 → 强制点映射

| # | 不变量 | 强制机制（不是"约定"） | 现状缺口 |
|---|---|---|---|
| 1 | 一个 Run 绑定且只绑定一个 Revision | `platform_run_design_bindings` PK=`run_id`；v2 提交前必须解析出 binding | ⚠️ 目前 `rtl=null` 时无任何 revision 概念 |
| 2 | Canvas 后续修改不得改变已建 Run 的输入 | 执行期只读 binding 的 `inputs_json` / manifest；`registered` 分支必须改为读 revision 字节 | ⚠️ 现在执行时读仓库工作树（`read_repository_file`） |
| 3 | 历史 Revision 不可原地覆盖 | 只 INSERT；`UNIQUE(design_id, seq)`；无 UPDATE 语句；`snapshot_hash` 由内容决定 | — 新增能力，天然成立 |
| 4 | 一个 Revision 可建多个 Run | `platform_run_design_bindings` 无 `UNIQUE(design_revision_id)` | — |
| 5 | 正式 Artifact 可追溯到 Revision | 写入时把 `design_revision_id` + `snapshot_hash` + `design_config_hash` + `binding_checksum` 注入 report 与 manifest（见 provenance 文档 §3） | ⚠️ `WorkflowReportV2` 无 revision 字段 |
| 6 | Run 创建失败不产生不完整权威 Run 记录 | v2：`create(run, PENDING)` → `INSERT binding` → `pool.submit` 严格按序，任一步失败都把 run 标 `ERROR`（reason=`binding_failed`/`executor_rejected`）并返回 5xx，不返回 202（workflow 文档 §4.1） | ⚠️ `service.py:285-286` 先落库后提交，`submit` 抛错会留下 PENDING |
| 7 | Run 执行失败不破坏 Revision | 执行只读 revision；失败写 run/attempt/execution，不写 revision | — 只要不写即可 |
| 8 | Revision 文件内容必须哈希校验 | 提交时算 `file_digest`；读取时 `artifact.checksum == file_digest`，不符即 `ArtifactIntegrityError`，不降级 | ⚠️ 现有 `RTLBundle` 有 checksum 但 `read_bundle` 不比对 |
| 9 | 历史 Revision 重跑必须新建 Run | 重跑入口只接受 `revision_id` 作为输入，服务端新建 run_id | ⚠️ `V2RerunRequest` 目前是"在既有 run 上续跑"（`schemas.py:142-156`） |
| 10 | Manifest 必须含 Revision 身份与 Snapshot Hash | revision manifest 自身含；run 侧 report/manifest 引用 binding | ⚠️ 现有 report 只有 `rtl_bundle`（无 revision） |

**第 1 条是根**：只要 binding 是"旁路写入、执行不读"，其余 9 条都会退化为文档承诺。

---

## 7. 与现有两条执行链的接线点 🔮

| 链路 | 现在怎么提交 | 需要插入的位置 | 不能做的事 |
|---|---|---|---|
| v2（`POST /v2/runs`） | `V2RunRequest` → `mgr.submit` → `_records.create` → 单线程 `_pool.submit`（`service.py:276-287`，`max_workers=1`） | ①`_validate` 之后解析 `design_revision_id`；②严格按序 `create(PENDING)` → `INSERT binding` → `pool.submit`，任一步失败置 `ERROR` 并返回 5xx（不返回 202）；③`initial_state_v2` 把 binding 引用写入 State（`graph.py:48-75` 已在做 request/profile 落盘） | 不得在 Node 内解析 revision（EDA 逻辑不进 Node，绑定解析也不应进） |
| 企业（`POST /v3/.../execution/jobs`） | `policy.approved_payload()` 生成 `command/stage/argv/params/workdir/mounts` → `jobs.submit`（`execution.py:110-125`） | `approved_payload` 增加 `design_binding` 子对象，**只含三键** `design_revision_id`/`snapshot_hash`/`binding_checksum`（不内联 `inputs`）；Worker 按 `run_id` 读绑定行复算后再校验 | 不得让 LLM 或客户端构造 `argv`/`mounts`（`commands.py:112-121` 已限制）；不得让客户端传 `snapshot_hash`/`inputs` |

企业链路的硬事实：`platform_jobs` 没有 design 列，`base_run_id` 允许 NULL（`platform_db.py:218`），`request_hash` 是对 `{"payload","resources"}` 的 canonical hash（`queue.py:122-129`）。因此 binding 一旦进入 `payload`，**自动进入 `request_hash` 与幂等判定**——这正好满足"同一 revision + 同一配置"重放幂等、"不同 revision"必然新请求。

---

## 8. 证明清单（落地后如何证明闭环成立）

以下每条都应在实现阶段写成可执行断言（不是文档承诺）：

1. **不变量 1/2**：创建 run 后修改 draft 并再次提交 revision，原 run 的 `GET /runs/{id}/artifacts` 与 report 中所有 RTL checksum 不变；重新执行该 run 的唯一入口产生新 `run_id`。
2. **不变量 3**：对同一 `(design_id, seq)` 二次 INSERT 必失败；对 revision 行执行 UPDATE 在代码中无调用点（`grep` 证明，而非权限）。
3. **不变量 4**：同一 `design_revision_id` 创建 N 个 run，N 行 binding，`inputs_json` 逐字节相同。
4. **不变量 5/10**：任取一个 netlist/waveform/formal 产物，按 `artifact → run → binding → revision → design` 四跳查询成功，且 `snapshot_hash` 与 revision manifest 重算一致。
5. **不变量 6**：注入"提交后立刻失败"的路径（例如 pool 已关闭），断言不留下 `PENDING` run 且无孤儿 binding。
6. **不变量 8**：篡改一个 blob（同 key 异内容），读取 revision 时抛 `ArtifactIntegrityError`，且不返回任何降级结果。
7. **不变量 9**：用历史 revision 重跑，新 run 的 `created_at` 晚于 revision，`design_revision_id` 相同。

---

## 9. 风险与开放问题

| # | 风险/问题 | 影响 | 建议 |
|---|---|---|---|
| R1 | 服务端 Draft 会引入"最后写入者赢"的多标签页冲突 | 用户设计丢失 | 乐观锁 `draft_version` + 409 返回当前版本；前端保留本地副本并提供"以服务端为准/以本地为准" |
| R2 | 图模型（`CanvasDoc`）与 RTL 源文件是两种东西，需求把它们都归入 Canvas | 无法从图直接产出可仿真 RTL | 明确：**Revision 的权威是 RTL 文本**，块图是辅助视图；若要做"图→RTL"，必须新增确定性 emitter（当前无，`web/src/lib` 内无任何 emitter 符号）并单独评审 |
| R3 | 企业链路 job 可以没有 run（`base_run_id` NULL） | 该 job 的产物无法追溯 revision | 建议强制 `design_binding`，并为无 run 的 job 生成 `run_id` 行 |
| R4 | `snapshot_hash` 算法一旦上线不可改 | 改算法等于全部历史 revision 失效 | 在 manifest 内写 `schema_version`；算法变更必须新增 `snapshot_hash_v2` 字段而非重算旧值 |
| R5 | 惰性合成注册设计 revision 会在 run 创建路径写库 | 写放大、并发 upsert 竞争 | `UNIQUE(design_id, snapshot_hash)` + `INSERT ... ON DUPLICATE KEY` 后回读；失败即 fail-closed |
| R6 | Revision 与 `verification_package` 绑定 | 换包必须新建 revision（于是必然是新 run） | 把 `verification_package` 放进 `design_configuration` 并纳入 `snapshot_hash`；run 级 seed/timeout/工具链只进 `config_hash`，否则"同 revision 换 seed"会伪造出新 revision（§5.5） |

---

## 10. 分阶段落地顺序（每步独立可验收） 🔮

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0-A | 快照算法与模型（`app/models/design_snapshot.py`）+ 纯单元测试，不写库 | 同输入同 hash；篡改任一字节 hash 变化；大小写碰撞/`..`/保留名全部拒绝；run 级覆盖只改 `config_hash`、不改 `snapshot_hash` |
| P0-B | `platform_designs` / `platform_design_revisions` + 迁移 + 提交/查询/恢复服务 | 不变量 3/4/8 的自动化断言通过 |
| P0-C | `platform_run_design_bindings` + v2 提交入口接线 | 不变量 1/2/6/9 通过；历史 run 仍可读（binding 可为 NULL 但必须在 API 上显式标注 `legacy`） |
| P1-A | Canvas 服务端 Draft + 冲突检测 + 提交 Revision | Draft 不可写 Revision；提交幂等；历史恢复不产生 plan diff |
| P1-B | Revision Diff（输入）+ Regression Diff（结果）分离 | 两个端点互不复用结果数据 |
| P2-A | 派生文件索引（跨 revision 查 blob）、LLM 提案与 revision 的关联 | 索引可从 manifest 重建 | ✅
| P2-B | 企业链路 binding 强制化 + Worker 校验 | 无 binding 的 job 被拒（`NOT_INSTALLED` 之外的独立错误码） | ✅ |

**落地状态**：P0-A/P0-B/P0-C 已完成（`app/models/design_snapshot.py`、`app/design/`、迁移
`phase13_design_management` + `phase13_run_design_bindings`）；P1-A 已完成 HTTP 层
（`app/api/v3/designs.py`，逐条差异见 `canvas-persistence-design.md` §4.1）；
P1-B 已完成（`app/models/design_diff.py` + `app/design/diff.py`、
`app/models/regression_diff.py` + `app/regression/diff.py`、`app/api/v3/diffs.py`，
两个端点不共享数据路径，见同文档 §4.2 与 provenance 文档 §5.5/§6.5）。
P2-A 已完成（`platform_design_files` 派生索引 + `app/design/file_index.py`、LLM 提案关联
`app/design/proposal_link.py`、三个端点 `app/api/v3/design_index.py`，索引可从 manifest
重建，见 `design-provenance-and-revision-diff.md` §4.4 与 `canvas-persistence-design.md` §4.3）。
P2-B 已完成：企业提交必须选择已提交的 revision，作业与绑定同事务提交。Worker 按 `job_id + scope` 校验绑定并只读挂载版本工程；登记仿真写回前比对容器版本标签和实际输入摘要。历史验收见 Git 中的 `PROGRESS.md` P2-B 小节，当前验收见 [unified-design-to-eda-acceptance.md](unified-design-to-eda-acceptance.md)，接口与错误语义见 `run-design-binding-design.md`。

设计级 Run 路由、企业多阶段 Run/重试、新的编辑权限与前端版本选择未在 P2-B 接入。

**刻意的"不做"**：不做 MinIO 单对象删除与 GC（后端无删除能力，审计 §2）；不做 Revision 行的物理删除；不做"图→RTL"生成；不把 `platform_canvas_proposals` 改造成 revision 表。

---

## 11. 交叉引用

- 表清单、`artifacts` 语义、MinIO key 规则、事件流：`execution-evidence-audit.md` 第 1/2/5 节
- v2 执行链 14 个持久化点与"证据蒸发"结论：同文档第 3 节
- 企业链 fencing / 租约 / 容器标签：同文档第 4 节
- 复用矩阵与缺口五桶：同文档 D/E 节
