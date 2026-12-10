# MySQL 持久化 DDL 与迁移边界草案

> 状态：**已否决（保留为备忘录）**。本草案假设存在"用户手改源文件 → 保存新版本 → 再打快照 → 重跑任务"的输入复用路径；
> 实际路线是**端到端一次性生成**（自然语言 → Spec → RTL → 仿真 → 交付包），Agent 中间产物不对外复用，
> 因此 `projects` / `project_files` / `file_versions` / `snapshots` / `verification_tasks` 等表均无写入者。
> 真正落地的是 `artifacts` 单表 + MinIO 的可靠性改造，见 §8 与 Git 历史中的 `PROGRESS.md`「MySQL + MinIO 持久化可靠性改造」。
> 历史状态：草案 v0.1，日期 2026-11-21，从未接线。
> 保留原因：复合外键、软删除唯一键、GC 反连接等结论在将来真要做输入复用时仍可直接取用。
> 目标库：`mysql:8.4`（COMPAT.md §7 锁定 `mysql:8.4@sha256:a81d0439…`，服务端 8.4.13）。
> 8.0.16+ 才真正强制 `CHECK`；本文档的 `CHECK` 不是可选项，落地前必须核对服务端版本。

---

## 0. 一句话结论

现有 `artifacts` 表是**运行产物**索引（run 作用域、只增、由工具写入），而用户要的
"项目 → 文件树 → 版本 → 快照 → 任务"是**源文件**模型（project 作用域、有 current 指针、
要乐观锁）。两者语义不同，**不合并**：新建一组表，与 `artifacts` 并行存在，
靠 `task_artifacts` 的软引用连起来。字节一律进 MinIO，键改成内容寻址
`blobs/sha256/<前2位>/<后62位>`，不用 `files/123/v4`。

---

## 1. 现状（已核实，勿凭印象）

| 事实 | 出处 |
|---|---|
| MySQL 只存元信息，MinIO 存字节；本地目录是权威副本的工作缓存 | `app/storage/backend.py` 模块文档 |
| `artifacts` 单表，PK `(run_id, name, version)`，重复登记**同内容幂等**、异内容才是 `ArtifactIntegrityError`（MySQL `ER_DUP_ENTRY=1062` 回查校验）；无 project/task 列、无外键 | `app/persistence/artifact_index.py` |
| 该表由 `MySQLArtifactIndex.ensure_schema()` 用 `CREATE TABLE IF NOT EXISTS` 自动建，**不做隐式迁移** | `ensure_schema()` |
| 连接是 `autocommit=True`，每操作独立连接 | `connection()` |
| `checksum` 是 `CHAR(71)`，带 `sha256:` 前缀 | `SCHEMA_TEMPLATE` |
| MinIO object key 就是 `ArtifactRef.relative_path`（`<run>/<name>/vNNNN/<file>`） | `app/models/artifacts.py:87-89` |
| 版本号由 `ArtifactStore._allocate_version()` 用 `Path.mkdir()` 的原子性竞争得出（跨进程安全，不是"猜"）；序号起点取本地与索引的较大者 | `app/storage/artifact_store.py` |
| v2 运行状态在独立 SQLite，`PRAGMA user_version=1`，版本不符即拒绝启动，`workers != 1` 抛错 | `app/api/v2/store.py:25-44` |
| 端到端没有 users / projects / snapshots 表；单 Bearer token 不等于多用户 | 全仓 grep 无命中 |

结论：**项目/文件/快照/任务四类实体在库里完全空缺**，这不是"改个字段"能补的。

---

## 2. 表清单与关系

```
projects ─┬─ project_members
          ├─ project_files ──┐
          │                  └─ file_versions ──┐ (digest)
          ├─ snapshots ── snapshot_entries ─────┤
          │     │                              └─ blobs  ← MinIO 对象
          │     └────────────┐
          └─ verification_tasks ── task_artifacts ──(软引用)── artifacts
```

| 表 | 作用 | 写入者 | 可变性 |
|---|---|---|---|
| `projects` | 项目根 | API | `name`/`description` 可改 |
| `project_members` | 角色（OWNER/MAINTAINER/ENGINEER/VIEWER） | API | 可增删 |
| `project_files` | 文件树节点（路径 → current 版本指针） | API | 指针 + 软删除 |
| `file_versions` | 不可变版本 | API | **只增** |
| `blobs` | 内容寻址 + 补偿状态机 | API / GC | `state` 单向推进 |
| `snapshots` | 快照头（manifest 摘要） | API | **只增**（内容相同则复用） |
| `snapshot_entries` | 快照条目（path → file_version） | API | **只增** |
| `verification_tasks` | 验证任务，**强制绑定快照** | API | 状态单向推进 |
| `task_artifacts` | 任务产出 → `artifacts` 三元组软引用 | worker | 只增 |
| `schema_migrations` | 迁移版本与文件校验和 | 启动 | 只增 |

### 关键设计决策（含取舍）

1. **内容寻址，不用 `files/{id}/v{n}`**
   同一份字节被两个路径引用时只存一份；回滚是改指针，不是复制对象；
   篡改由 sha256 直接检出（与现有 `ArtifactStore` 的校验口径一致）。
   代价：无法按对象键猜内容，`file_versions` 必须 join。

2. **`snapshots` 对 `(project_id, digest)` 唯一**
   相同内容重复打快照是幂等的，复用同一 `id`。代价：第二次带不同 `label` 时
   不能改第一次的 label——`label` 只在首次插入生效，重复请求须 label 相同，否则 409。

3. **复合外键防跨项目引用**（本草案最重要的正确性手段）
   - `file_versions (file_id, project_id) → project_files (id, project_id)`
   - `snapshot_entries (project_id, file_version_id) → file_versions (project_id, id)`
   - `snapshot_entries (snapshot_id, project_id) → snapshots (id, project_id)`
   - `verification_tasks (snapshot_id, snapshot_digest) → snapshots (id, digest)`

   最后一条直接实现"任务必须绑定不可变快照"：`snapshot_digest` 非空，
   且数据库层禁止它和 `snapshots.digest` 不一致。客户端只传 `snapshot_id`，
   digest 由服务端从 `snapshots` 读出，**客户端无法伪造绑定**。
   `project_id` 冗余在两处，代价是多一个索引，换来"跨项目静默串数据"变成硬失败。

4. **软删除不破坏唯一键**：`deleted_marker BIGINT UNSIGNED NOT NULL DEFAULT 0`，
   删除时置为本行 `id`；唯一键是 `(project_id, path, deleted_marker)`。
   活记录 marker=0，同路径只可能有一条；历史删除各有唯一 marker，不冲突。
   不用 `deleted_at IS NULL` 做唯一键——MySQL 唯一索引里 NULL 不等于 NULL，挡不住重复。

5. **不用 outbox 表**：`blobs.state`（PENDING → COMMITTED / ORPHAN）本身就是意图登记。
   `blobs` 行先落库再写 MinIO，任何一步失败都留下可回收状态，不会出现
   "MinIO 有对象但库里没人知道"。

6. **不维护 `refcount`**：GC 用 `NOT EXISTS (SELECT 1 FROM file_versions …)` 判定，
   避免计数器与真相漂移。代价：GC 是全表反连接，几十万行以内可接受。

7. **artifact 版本 ≠ 文件版本**：`artifacts.version` 与 `file_versions.version`
   是两套序列（前者 run 级、后者 file 级），代码与文档里必须写全名，禁止简称 `version`。

---

## 3. DDL

文件形态建议 `app/persistence/migrations/0001_projects.sql`，由迁移器按 `schema_migrations`
顺序应用；**不要**塞进 `ensure_schema()`（那是"缺表就建"，无法表达版本）。

```sql
-- ---------------------------------------------------------------------------
-- 0001_projects.sql  依赖：MySQL 8.0.16+（CHECK 强制）。全部时间为 UTC。
-- 约定：只增不删；外键一律 ON DELETE RESTRICT，不做级联删除。
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INT UNSIGNED NOT NULL,
    checksum   CHAR(64)     NOT NULL,   -- 迁移文件的 sha256（不含 "sha256:" 前缀）
    applied_at DATETIME(6)  NOT NULL,
    PRIMARY KEY (version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 项目根。slug 全局唯一，作为对外可读标识；id 不作为授权依据。
CREATE TABLE IF NOT EXISTS projects (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    slug          VARCHAR(64)     NOT NULL,
    name          VARCHAR(200)    NOT NULL,
    description   VARCHAR(2000)   NULL,
    owner_subject VARCHAR(191)    NOT NULL,   -- 暂存 OIDC subject，Phase D 再建 users 表回填
    created_at    DATETIME(6)     NOT NULL,
    archived_at   DATETIME(6)     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_projects_slug (slug)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 成员与角色。新增角色须 ALTER TABLE，视为 schema 变更（版本号 +1）。
CREATE TABLE IF NOT EXISTS project_members (
    project_id BIGINT UNSIGNED NOT NULL,
    subject    VARCHAR(191)    NOT NULL,
    role       ENUM('OWNER','MAINTAINER','ENGINEER','VIEWER') NOT NULL,
    added_at   DATETIME(6)     NOT NULL,
    PRIMARY KEY (project_id, subject),
    KEY idx_members_subject (subject),
    CONSTRAINT fk_members_project FOREIGN KEY (project_id)
        REFERENCES projects (id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 文件树节点。path 是项目内相对路径（posix 分隔符），唯一。
-- deleted_marker：0=存活，删除时置为本行 id，用于释放 (project_id, path) 唯一键。
-- current_version_id 允许 NULL 的唯一理由：创建事务的中间态（先插行再插版本）。
--   对外读取必须带 `current_version_id IS NOT NULL`，API 永不返回该中间态。
--   故意**不建**到 file_versions 的外键：两表互相引用，MySQL 不允许循环外键依赖；
--   指针与版本的一致性由 §4.1 的同一事务 + §6 反证 4 的一致性检查保证。
-- version_seq 是该文件的版本号分配器（见 §4.1 的原子取号）。
CREATE TABLE IF NOT EXISTS project_files (
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id         BIGINT UNSIGNED NOT NULL,
    path               VARCHAR(512)    NOT NULL,
    current_version_id BIGINT UNSIGNED NULL,
    version_seq        INT UNSIGNED    NOT NULL DEFAULT 0,
    deleted_marker     BIGINT UNSIGNED NOT NULL DEFAULT 0,
    created_at         DATETIME(6)     NOT NULL,
    updated_at         DATETIME(6)     NOT NULL,
    deleted_at         DATETIME(6)     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_files_live (project_id, path, deleted_marker),
    -- 供 file_versions 的复合外键引用
    UNIQUE KEY uk_files_id_project (id, project_id),
    KEY idx_files_project_updated (project_id, updated_at),
    CONSTRAINT fk_files_project FOREIGN KEY (project_id)
        REFERENCES projects (id) ON DELETE RESTRICT,
    CONSTRAINT ck_files_deleted_marker CHECK (
        (deleted_at IS NULL AND deleted_marker = 0)
        OR (deleted_at IS NOT NULL AND deleted_marker <> 0)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 内容寻址。digest = 64 位小写 hex（**不带** sha256: 前缀，与 artifacts.checksum 不同）。
-- storage_key 固定为 blobs/sha256/<digest 前2位>/<digest 后62位>。
-- state：PENDING 已登记未提交 → COMMITTED 已被引用 / ORPHAN 待回收。
--   ON DUPLICATE 时**只做 no-op**，绝不把已 COMMITTED 打回 PENDING（否则 GC 会误删）。
CREATE TABLE IF NOT EXISTS blobs (
    digest      CHAR(64)        NOT NULL,
    size_bytes  BIGINT UNSIGNED NOT NULL,
    media_type  VARCHAR(128)    NOT NULL,
    storage_key VARCHAR(255)    NOT NULL,
    state       ENUM('PENDING','COMMITTED','ORPHAN') NOT NULL DEFAULT 'PENDING',
    created_at  DATETIME(6)     NOT NULL,
    committed_at DATETIME(6)    NULL,
    orphaned_at DATETIME(6)     NULL,
    PRIMARY KEY (digest),
    UNIQUE KEY uk_blobs_storage_key (storage_key),
    KEY idx_blobs_state_created (state, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 不可变版本。version 是该 file 内的 1,2,3…；唯一键是并发下的最后防线。
CREATE TABLE IF NOT EXISTS file_versions (
    id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    file_id    BIGINT UNSIGNED NOT NULL,
    project_id BIGINT UNSIGNED NOT NULL,
    version    INT UNSIGNED    NOT NULL,
    digest     CHAR(64)        NOT NULL,
    size_bytes BIGINT UNSIGNED NOT NULL,
    created_at DATETIME(6)     NOT NULL,
    created_by VARCHAR(191)    NOT NULL,
    message    VARCHAR(500)    NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_versions_file_version (file_id, version),
    UNIQUE KEY uk_versions_project_id (project_id, id),   -- 供 snapshot_entries 复合外键
    KEY idx_versions_file_project (file_id, project_id), -- 供 fk_versions_file
    KEY idx_versions_digest (digest),
    CONSTRAINT fk_versions_file FOREIGN KEY (file_id, project_id)
        REFERENCES project_files (id, project_id) ON DELETE RESTRICT,
    CONSTRAINT fk_versions_blob FOREIGN KEY (digest)
        REFERENCES blobs (digest) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 快照头。digest = sha256(有序 (path, file_digest) 串)，公式见 §4.2。
-- (project_id, digest) 唯一 → 同内容快照幂等复用。
CREATE TABLE IF NOT EXISTS snapshots (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id  BIGINT UNSIGNED NOT NULL,
    digest      CHAR(64)        NOT NULL,
    label       VARCHAR(128)    NULL,
    parent_id   BIGINT UNSIGNED NULL,
    entry_count INT UNSIGNED    NOT NULL,
    created_at  DATETIME(6)     NOT NULL,
    created_by  VARCHAR(191)    NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_snapshots_project_digest (project_id, digest),
    UNIQUE KEY uk_snapshots_id_project (id, project_id),
    UNIQUE KEY uk_snapshots_id_digest (id, digest),        -- 供 verification_tasks 复合外键
    KEY idx_snapshots_parent (parent_id, project_id),      -- 供 fk_snapshots_parent
    CONSTRAINT fk_snapshots_project FOREIGN KEY (project_id)
        REFERENCES projects (id) ON DELETE RESTRICT,
    CONSTRAINT fk_snapshots_parent FOREIGN KEY (parent_id, project_id)
        REFERENCES snapshots (id, project_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 快照条目。复合外键保证：版本属于同项目的文件，快照属于同项目。
CREATE TABLE IF NOT EXISTS snapshot_entries (
    snapshot_id     BIGINT UNSIGNED NOT NULL,
    project_id      BIGINT UNSIGNED NOT NULL,
    path            VARCHAR(512)    NOT NULL,
    file_version_id BIGINT UNSIGNED NOT NULL,
    digest          CHAR(64)        NOT NULL,
    size_bytes      BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (snapshot_id, path),
    KEY idx_entries_snapshot_project (snapshot_id, project_id), -- 供 fk_entries_snapshot
    KEY idx_entries_version (project_id, file_version_id),      -- 供 fk_entries_version
    KEY idx_entries_digest (digest),
    CONSTRAINT fk_entries_snapshot FOREIGN KEY (snapshot_id, project_id)
        REFERENCES snapshots (id, project_id) ON DELETE RESTRICT,
    CONSTRAINT fk_entries_version FOREIGN KEY (project_id, file_version_id)
        REFERENCES file_versions (project_id, id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 验证任务。id 即 run_id（与 artifacts.run_id、v2 SQLite 的 runs.run_id 同值）。
-- 本表与 SQLite 状态库是**影子关系**，本期不双向同步（见 §5.2 冲突 4）。
CREATE TABLE IF NOT EXISTS verification_tasks (
    id              VARCHAR(128)    NOT NULL,
    project_id      BIGINT UNSIGNED NOT NULL,
    snapshot_id     BIGINT UNSIGNED NOT NULL,
    snapshot_digest CHAR(64)        NOT NULL,
    design          VARCHAR(128)    NOT NULL,
    request         JSON            NOT NULL,
    status          VARCHAR(16)     NOT NULL,
    isolation       VARCHAR(16)     NOT NULL,
    submitted_at    DATETIME(6)     NOT NULL,
    started_at      DATETIME(6)     NULL,
    finished_at     DATETIME(6)     NULL,
    report_artifact VARCHAR(128)    NULL,   -- artifacts.name，配合 id 定位报告
    errors          JSON            NOT NULL DEFAULT (JSON_ARRAY()),
    PRIMARY KEY (id),
    KEY idx_tasks_project_submitted (project_id, submitted_at),
    KEY idx_tasks_snapshot (snapshot_id, snapshot_digest),
    KEY idx_tasks_status (status),
    CONSTRAINT fk_tasks_project FOREIGN KEY (project_id)
        REFERENCES projects (id) ON DELETE RESTRICT,
    CONSTRAINT fk_tasks_snapshot FOREIGN KEY (snapshot_id, snapshot_digest)
        REFERENCES snapshots (id, digest) ON DELETE RESTRICT,
    CONSTRAINT ck_tasks_status CHECK (status IN
        ('PENDING','RUNNING','PASSED','FAILED','BLOCKED','INTERRUPTED','ERROR')),
    CONSTRAINT ck_tasks_isolation CHECK (isolation IN ('docker','none'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 任务产出 → artifacts 三元组。**故意不加到 artifacts 的外键**：
--   该表名可配（CDA_MYSQL_TABLE）且由 ensure_schema() 自动建，DDL 不假设它存在。
-- 孤儿引用由一致性检查清理（§6 反证 4）。
CREATE TABLE IF NOT EXISTS task_artifacts (
    task_id          VARCHAR(128) NOT NULL,
    artifact_run_id  VARCHAR(128) NOT NULL,
    artifact_name    VARCHAR(128) NOT NULL,
    artifact_version INT          NOT NULL,
    artifact_sha256  CHAR(64)     NOT NULL,   -- artifacts.checksum 去掉前缀后的值，便于校验
    linked_at        DATETIME(6)  NOT NULL,
    PRIMARY KEY (task_id, artifact_run_id, artifact_name, artifact_version),
    KEY idx_task_artifacts_run (artifact_run_id),
    CONSTRAINT fk_task_artifacts_task FOREIGN KEY (task_id)
        REFERENCES verification_tasks (id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
```

---

## 4. 事务边界

新持久化层必须**显式事务**（`autocommit=False`），与现有 `MySQLArtifactIndex`
的 `autocommit=True` 风格不同。以下伪 SQL 中的 `%s` 是参数占位。

### 4.1 PUT 文件（`If-Match` 乐观锁）

```
0. 校验：path 合法性（禁 .. / 绝对路径 / 控制字符 / 空段 / 尾随空格）、
   body ≤ 上限、media_type 白名单、成员角色 ≥ ENGINEER
1. BEGIN
2. INSERT INTO project_files (project_id, path, deleted_marker, created_at, updated_at)
       VALUES (%s, %s, 0, %s, %s)
   ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)          -- 已存在则取 id
3. SELECT id, current_version_id, version_seq FROM project_files
    WHERE id = %s FOR UPDATE
4. 若请求带 If-Match: "v{n}"：
     SELECT version FROM file_versions WHERE id = <current_version_id>
     version <> n 或 current_version_id IS NULL → ROLLBACK，412 Precondition Failed
   若请求不带 If-Match 且 current_version_id IS NOT NULL → ROLLBACK，428 Precondition Required
   （ETag 用人类可读的 `v{n}`；CAS 条件在第 13 步用 `current_version_id`，不用 version）
5. digest = sha256(body);  storage_key = 'blobs/sha256/' || left(digest,2) || '/' || right(digest,62)
6. INSERT INTO blobs (digest, size_bytes, media_type, storage_key, state, created_at)
       VALUES (..., 'PENDING', %s) ON DUPLICATE KEY UPDATE blobs.digest = blobs.digest
7. COMMIT                                    ← 意图先落库，再碰对象存储
8. MinIO：HEAD storage_key；不存在则 put_object(body)
9. BEGIN
10. UPDATE project_files SET version_seq = LAST_INSERT_ID(version_seq + 1)
     WHERE id = %s;
    v = SELECT LAST_INSERT_ID()               ← 原子取号，无重试
11. INSERT INTO file_versions (file_id, project_id, version, digest, size_bytes, ...)
       VALUES (%s, %s, v, digest, ...)
12. new_vid = LAST_INSERT_ID()
13. UPDATE project_files SET current_version_id = new_vid, updated_at = %s
     WHERE id = %s AND current_version_id <=> %s      ← 再 CAS 一次（第 4 步之后可能被抢）
    affected_rows == 0 → ROLLBACK，409 Conflict
14. UPDATE blobs SET state='COMMITTED', committed_at=%s
     WHERE digest=%s AND state='PENDING'
15. COMMIT
16. 返回 201 + ETag: "v{v}" + Location: /v2/files/{id}
```

要点：

- **两次 CAS**：第 4 步是早失败（省掉一次对象写入），第 13 步是真正的提交门。
  只有第 13 步 affected=1 的请求才算赢，其他全部 409。
- **`LAST_INSERT_ID(expr)` 原子取号**：`version_seq` 在 `FOR UPDATE` 的行上自增，
  无需 `MAX(version)+1` 重试；`uk_versions_file_version` 是最后防线，
  撞了说明语义已被破坏，直接报错而不是静默重试。
- **不要"先写 MinIO 再开事务"**：那样失败时对象无主。第 6 步的 PENDING 行就是所有权凭证。
- 第 12、13 步之间不能有 IO；同事务内完成。

### 4.2 建快照（一致性读）

```
1. SET TRANSACTION ISOLATION LEVEL REPEATABLE READ
2. START TRANSACTION WITH CONSISTENT SNAPSHOT        ← 必须：全表读来自同一 MVCC 快照
3. SELECT f.path, f.current_version_id, v.digest, v.size_bytes
     FROM project_files f
     JOIN file_versions v ON v.id = f.current_version_id
    WHERE f.project_id = %s AND f.deleted_marker = 0
    ORDER BY f.path
4. digest = sha256( concat(path || '\0' || file_digest || '\n' for each row) )
   entry_count = 行数
5. INSERT INTO snapshots (project_id, digest, label, parent_id, entry_count, ...)
       VALUES (...)
       ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)      -- 幂等复用
6. 若上一步是新插入：批量 INSERT snapshot_entries（数据即第 3 步结果）
7. COMMIT
```

要点：

- **必须在一个 `REPEATABLE READ` 事务里读完整张表**。分批开连接读会得到一个
  "从未真实存在过"的 path/version 组合——`path` 在 A 时刻不存在、B 时刻存在，
  混进同一份清单。
- 第 5 步若复用已有快照，`label` 必须与已有值一致（`NULL` 与 `NULL` 也算一致），
  否则 409；**不要**为了容纳新 label 而 UPDATE 已有快照行（快照不可变）。
- `snapshot_entries.digest` 是冗余列，用于写入后自校验：入库后重算 §4.2 第 4 步，
  不等于 `snapshots.digest` 即回滚。这条自校验是防"清单与头不一致"的唯一手段。

### 4.3 提交验证任务

```
1. 请求只接受 snapshot_id（整数）。显式拒绝 "latest" / 缺省 / 传 digest 字符串。
2. BEGIN
3. SELECT id, digest FROM snapshots WHERE id = %s AND project_id = %s
        → 无行：404（不区分"不存在"与"不属于你"，避免探测）
4. INSERT INTO verification_tasks
       (id, project_id, snapshot_id, snapshot_digest, design, request, status, isolation, ...)
       VALUES (run_id, %s, %s, <第3步读出的 digest>, ...)
5. COMMIT
6. 物化：按 snapshot_entries 从 MinIO 取每个 digest → scratch/<run_id>/inputs/<path>
   逐个校验 sha256，任一不符即整单失败（不降级、不跳过）
7. 工作流只读 scratch/<run_id>/inputs/，**禁止**回查 project_files.current_version_id
```

要点：

- `snapshot_digest` 由服务端从表里读出，**不是**客户端传的字段；配合
  `fk_tasks_snapshot (snapshot_id, snapshot_digest) → snapshots (id, digest)`，
  客户端在协议层就无法构造"绑了 A 的快照却声称 B 的摘要"。
- 任务一旦落库，`snapshot_id`/`snapshot_digest` 永不更新。要换基线就新建任务，
  不复用 `run_id`（与现有"失败版本保留、不覆盖历史"一致）。

### 4.4 GC（离线，不在请求链路）

```sql
-- 1) 超时 PENDING 降级为 ORPHAN（先只标记，不删对象）
UPDATE blobs SET state='ORPHAN', orphaned_at=NOW(6)
 WHERE state='PENDING' AND created_at < NOW(6) - INTERVAL 30 MINUTE;

-- 2) 取可回收清单：ORPHAN 且已过冷却期且无任何版本引用
SELECT b.digest, b.storage_key
  FROM blobs b
 WHERE b.state='ORPHAN'
   AND b.orphaned_at < NOW(6) - INTERVAL 24 HOUR
   AND NOT EXISTS (SELECT 1 FROM file_versions v WHERE v.digest = b.digest);
```

应用层对每条：先 `HEAD` 确认对象存在 → `remove_object` → 删除前再执行一次带
`NOT EXISTS` 的 `DELETE`（`DELETE FROM blobs WHERE digest=%s AND state='ORPHAN'`
且同一语句再嵌一次 `NOT EXISTS`），`affected_rows=1` 才算回收成功。

**两级延迟**（30 分钟 + 24 小时）不是冗余：第一级吸收正常的慢请求，
第二级吸收"刚被引用但事务还没提交"的时间窗。任何一级都不能省。

---

## 5. 迁移边界

### 5.1 本期做 / 不做

做：

- 新增 §3 全部表，**不改现有任何表结构**；
- 新代码路径只写新表；旧路径完全不知情；
- 新增独立开关，默认关闭。

不做：

- **不回填历史 artifact 到 `project_files`**。历史 run 没有 project 归属，
  编造归属等于伪造来源；历史产物继续留在 `artifacts` + `artifacts/` 目录，只读。
- 不引入 alembic / SQLAlchemy / ORM（现有 `app/persistence/` 是手写 pymysql，保持一致）。
- 不做 schema-per-tenant（单库单 schema + `project_id` 过滤；分库是另一个量级的工程）。
- 不做文件锁、协作编辑、目录级权限。
- 不改 `CDA_STORAGE_BACKEND` 默认值（仍可为 `local`）；不把 `path_of()` 迁到 MinIO。
- 不动 v2 的 SQLite 状态库（见冲突 4）。

### 5.2 与现有代码的 7 处冲突及处置

| # | 冲突 | 处置 |
|---|---|---|
| 1 | `artifacts` 表由 `ensure_schema()` 的 `CREATE TABLE IF NOT EXISTS` 建，不迁移 | 新 DDL **不 ALTER** 它；`task_artifacts` 因此**不建**到它的外键（软引用 + 一致性检查） |
| 2 | `artifacts.checksum` 是 `CHAR(71)` 带 `sha256:`；`blobs.digest` 是 `CHAR(64)` 纯 hex | 换算只在一处 helper（`strip_checksum_prefix` / `add_checksum_prefix`），`task_artifacts.artifact_sha256` 存去前缀值，禁止两套格式混传 |
| 3 | `artifacts` PK 是 `(run_id, name, version)`，无自增 id | `task_artifacts` 存三元组，不臆造 `artifact_id` |
| 4 | v2 运行状态在 SQLite（`user_version=1`），`workers != 1` 抛错 | `verification_tasks` 本期是**影子表**：只写不读、不与 SQLite 双向同步。要迁必须一次性切换，并保留 SQLite 只读快照作对照 |
| 5 | `ArtifactStore._allocate_version()` 只扫本地目录 | `project_files.version_seq` 是**另一套序列**。两者不可互推；文档与代码里写全 `artifact.version` / `file_version.version` |
| 6 | `MySQLArtifactIndex` 是 `autocommit=True`，每操作独立连接 | 新层用显式事务 + 连接池；**不要**复用 `MySQLSettings.connection()`，另建 `ProjectStore`。两者可共用同一 `CDA_MYSQL_*` 环境变量 |
| 7 | `path_of()` 有 6 处本地路径硬依赖（regression / schematic / v2 nodes） | 本期文件树只承诺"元数据 + MinIO blob"；`path_of()` 语义不变。要改路径语义必须单独立项，不能顺手做 |

### 5.3 开关与 fail-closed

沿用项目既有口径，**不静默降级**：

| 变量 | 取值 | 行为 |
|---|---|---|
| `CDA_PROJECT_STORE` | `off`（默认）/ `mysql` | `off` 时相关路由返回 `501 NOT_IMPLEMENTED`，不回落本地假实现 |
| 复用 | `CDA_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE` | 与 artifact 索引同源，但**独立表名前缀**，不读 `CDA_MYSQL_TABLE` |
| 新增 | `CDA_PROJECT_FILE_MAX_BYTES` | 缺省不设即拒绝启动（不猜上限） |

启动时：`SELECT MAX(version) FROM schema_migrations`，必须等于代码期望值，
否则 `ConfigurationError` 拒绝接管（与 `V2RunStore` 的 `user_version` 校验同精神）。

### 5.4 回滚

只新增表，所以回滚 = 按外键逆序 `DROP TABLE`：

```
task_artifacts → verification_tasks → snapshot_entries → snapshots
→ file_versions → project_files → project_members → projects → blobs → schema_migrations
```

`artifacts` 与 SQLite 状态库不受影响，回滚不丢历史。MinIO 里的 `blobs/` 前缀
对象由 GC 脚本按 `blobs` 表回收；回滚前**先跑完 GC 或整桶保留**，不要盲删桶。

### 5.5 工具链

- 迁移执行器：`scripts/mysql_migrate.py`（参数数组调 `mysql` 客户端，或直接用 pymysql 执行文件）。
  不 `shell=True`（红线 5）。
- 迁移文件校验和写入 `schema_migrations.checksum`；文件被改而不加版本号 → 拒绝执行。
- 版本探测与结论写 `COMPAT.md`，`mysql:8.4` 的 digest 沿用 §7 已锁定值。

---

## 6. 验收口径（可执行反证）

草案落地时，下面 6 条必须能**在真实 MySQL 8.4 上跑出失败**，否则等于没写约束：

1. **跨项目引用必失败**：项目 A 的快照插入一条指向项目 B 的 `file_version` → 外键报错。
2. **任务绑错摘要必失败**：`INSERT verification_tasks` 时 `snapshot_digest` 与实际快照不符 → 外键报错。
3. **乐观锁冲突**：两个连接各持同一 `If-Match` 提交 → 恰好一个 `affected_rows=1`，另一个 409。
4. **孤儿检测**：手工删除 `artifacts` 行后，一致性检查能列出对应的 `task_artifacts` 孤儿；
   检查脚本不得自动删除（只报告）。
5. **快照一致性**：并发 PUT 期间建快照，重算 §4.2 公式必须等于 `snapshots.digest`；
   用分批连接读的对照实现应当**可能**算不出匹配值（证明一致性读是必要的，不是装饰）。
6. **GC 不误删**：处于 `COMMITTED` 的 blob 在 `orphaned_at` 被手工置空后，GC 不得删除其对象。

上述反证放在 `tests/integration/`（需真实容器，标记 skip 当 MySQL 不可达），
**不得**用 mock 顶替——mock 证明不了外键和隔离级别。

---

## 7. 待定（需要决策，不阻塞 DDL 评审）

1. **`users` 表与 SSO**：本期用 `owner_subject` / `subject` / `created_by` 存 OIDC subject
   字符串（`VARCHAR(191)`）。Keycloak 是 UUID（36），Auth0 是 `auth0|…`（约 30），
   191 够用；但要不要建独立 `users` 表做展示名/邮箱，取决于 SSO 选型。
2. **path 规则细节**：是否允许目录层级（建议允许，如 `rtl/top.sv`）；
   必须禁止 `..`、绝对路径、空段、`//`、尾随 `/`、`\x00-\x1f` 控制字符、
   Windows 保留名（`CON`/`PRN`/`AUX`/`NUL`/`COM1..9`/`LPT1..9`）。
   大小写保持敏感（`utf8mb4_bin` 已区分）。
3. **快照保留策略**：每个项目最多 N 个快照 / 保留 M 天？建议先不限制，等有真实数据再定，
   避免过早引入"自动删历史"这种不可逆策略。
4. **`media_type` 冲突**：同一 digest 被两种 media_type 引用（`.sv` 与 `.v` 同字节）时，
   `blobs` 只保留首次写入值。是否要允许"同 digest 多 media_type"（拆从表）？
   建议先接受首次值，因为 media_type 只用于下载头，不影响内容正确性。

---

## 8. 实际落地的改造（2026-11-21）

与上面 10 张表无关；只加固 `artifacts` + MinIO 这条路。定位是三条判据：

1. MinIO 是字节的**权威副本**，本地 `artifacts/` 目录是可删缓存。
2. MySQL `artifacts` 表是元信息的**物化视图**，丢失可由 MinIO 重建。
3. 判据：**索引必须能只凭 MinIO 重建**；本地丢失只能变慢，不能丢数据或丢结论。

| 改动 | 解决了什么问题 |
|---|---|
| `record()` 幂等（1062 回查 checksum） | 缓存清空 / 换机器重跑同一 run 时版本号从 v0001 重来，旧实现必然报错 |
| `_allocate_version` 起点取 `max(本地, 索引)` | 仅有幂等 `record()` 还不够：缓存清空后**新内容**会撞上历史版本号而永远写不进去 |
| 写锁由全局改为 per-`(run_id, name)` | 原全局锁把一个 run 的 20+ 产物写入完全串行化，每个都含一次 MinIO put + 一次 MySQL insert |
| `put_bytes` 增加索引版本预检（`_guard_indexed_version`） | 写 MinIO 之前就拦住"同版本异内容"，不留半写状态 |
| `meta.json` 同步写入 MinIO | 索引重建的数据来源；本地和 MinIO 是同一份字节 |
| 新增 `list_prefix()` + `rebuild_index(run_id)` | 索引从"不可重建"变成可重建 |

**写入顺序（改造后）**：分配版本（起点取本地/索引较大者，`mkdir` 原子竞争）→ 索引预检 → 本地内容 + meta →
MinIO 内容 + meta → 索引幂等登记。任何一步失败都抛异常，不静默跳过。

**明确不做**：不做异步写 / outbox（会引入补偿与乱序，且当前同步写入的耗时不是瓶颈）；
不给中间产物建独立索引；不做 `users` / SSO。
