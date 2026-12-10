# Design Revision 与 Snapshot 设计

> 性质：🔮 架构设计。未修改任何代码、DDL、迁移或 API。
> 上位文档：[`design-management-architecture.md`](./design-management-architecture.md)（§4 实体裁决、§5 四层状态）。
> 本文回答三个问题：**快照里到底固定了什么、哈希怎么算、不可变性靠什么保证**。

---

## 1. 目标与非目标

| 目标 | 非目标 |
|---|---|
| 把"影响 EDA 结果的全部输入"冻结为一个可寻址对象 | 不做 EDA 结果缓存（结果仍由 run/artifact 承载） |
| 同内容必得同哈希，跨机器、跨时间可复算 | 不做"文件系统快照"或容器镜像固化 |
| 读取时能发现任何字节篡改 | 不做 MinIO 对象删除/GC（后端当前无单对象删除，审计 §2） |
| 历史 revision 永不修改，恢复靠新建 | 不做 revision 分支/合并（线性历史 + parent 指针） |

---

## 2. 数据结构

### 2.1 对象布局（复用现有桶与 key 规则）✅

Revision 的字节与 manifest 全部进入**同一个** Artifact 桶，key 沿用 `ArtifactRef.relative_path = <run_id>/<name>/v<version>/<filename>`（`app/models/artifacts.py:86-89`）。为了不与真实 run 混淆，使用**保留命名空间**：

| 对象 | `run_id` 位置 | `name` | `filename` | 说明 |
|---|---|---|---|---|
| 快照 manifest | `design-<design_id>` | `snapshot_<hash_hex>` | `snapshot.json` | 单个 JSON，含全部身份与文件清单 |
| 快照文件 blob | `design-<design_id>` | `file_<hash_hex[:24]>` | 原文件名 | 内容寻址；同内容只存一份 |
| Rev 提交 metadata | `design-<design_id>` | `revision_<rev_id>` | `revision.json` | 可选：便于只凭 MinIO 重建 revision 表 |

`run_id` 必须匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$`（`artifacts.py:21`），`design-<32hex>` 合法。长度上限 128，足够。

**为什么不新增桶**：`MinioArtifactBackend` 的桶来自配置（审计 §2.1），新增桶会让 `rebuild_index`、`storage_summary`、`probe` 全部要改；保留命名空间是零基础设施改动。

**为什么要 `revision.json`**：`artifacts` 索引可以从 MinIO 重建（`ArtifactStore.rebuild_index`，审计 §5），但 `platform_design_revisions` 不能。写入一份 `revision.json` 后，revision 表在极端情况下也能从对象层重建（与 `meta.json` 同思路）。代价：每次提交多一个对象。

### 2.2 Snapshot identity（唯一会被哈希的部分）

```json
{
  "schema_version": 1,
  "design_id": "3f6c...（32hex）",
  "design_key": "uart_tx",
  "top_module": "uart_tx",
  "entry_file": "rtl/uart_tx.sv",
  "include_dirs": ["rtl", "include"],
  "parameters": {"DATA_WIDTH": 8},
  "declared_ports": [
    {"name": "clk", "direction": "input", "width": 1},
    {"name": "tx", "direction": "output", "width": 1}
  ],
  "files": [
    {"path": "include/uart_pkg.svh", "role": "header",
     "size_bytes": 412, "file_digest": "sha256:9a1f..."},
    {"path": "rtl/uart_tx.sv", "role": "source",
     "size_bytes": 5231, "file_digest": "sha256:0c7d..."}
  ],
  "compile_order": ["rtl/uart_tx.sv"],
  "constraints": [
    {"name": "uart_sva", "kind": "sva", "digest": "sha256:5b2e..."}
  ],
  "design_configuration": {
    "verification_package": "enhanced-v1",
    "synthesis": {"target": "generic", "clock_period_ns": 10},
    "formal": {"mode": "prove", "depth": 40, "tasks": ["uart_sva"]}
  }
}
```

**identity 只含上列字段**。以下三类东西刻意不在 identity 内（否则会产生非确定性哈希或伪造新版本）：

| 不在 identity 内 | 去处 | 理由 |
|---|---|---|
| `files[].artifact`、`constraints[].artifact` | manifest 元数据（不参与哈希） | `ArtifactRef` 带 `created_at`/`version`，同内容重传会变 |
| `simulation{seed, timeout_s, waves, coverage, assertions, testbench}`、`enabled_eda_stages`、`execution_target`/`toolchain`、`resource_profile`、`llm_mode` | binding 的 `run_overrides` → `config_hash` | 需求 §5：同 revision 可换跑法与工具链（总纲 §5.5） |
| `limits`（32 / 1 MiB / 8 MiB）、`environment`、工具健康状态 | 代码常量、manifest 元数据 | 常量调大即让全部历史 hash 失效，不可接受 |

**identity 与 manifest 的区别**：manifest = identity + `{snapshot_hash, files_digest, design_config_hash, seq, parent_revision_id, files[].artifact, constraints[].artifact, limits, created_by, created_at, message}`。校验时只对 identity 重算，其余字段不影响哈希（§2.5）。

**字段来源（全部已在代码中存在）**：`files[].path/role/size_bytes` 与 `file_digest` 对应 `BundleFile` + `ArtifactRef.checksum`（`rtl_bundle.py:118-137`）；`include_dirs`/`parameters`/`entry_file`/`top` 对应 `BundleTextInput`（`rtl_bundle.py:92-115`）；`declared_ports` 对应 `DesignSpec.ports` → `DesignProfile.ports`（`registry.py:98`，用户设计由 `draft_json.declared_ports` 提供，可为 `null`）；`design_configuration.verification_package` 对应 `V2RunRequest` 与 `DesignProfile`（`api/v2/schemas.py:92-108`、`registry.py:84-109`）。

**`declared_ports` 的诚实约束**：它只能来自**显式声明**（注册设计 `spec.yaml` / 用户设计的 `draft_json.declared_ports`），**禁止由 parser 或正则从 RTL 文本反推**。为 `null` 时，结构 Diff 必须输出 `source: "unknown"`（见 provenance 文档 §5.3）。

### 2.3 哈希算法（五层，逐层确定）

```
L1  file_digest        = "sha256:" + sha256(utf8_bytes)
L2  files_digest       = "sha256:" + sha256(canonical_json(files[] 的四字段，按 path 的 casefold 升序))
L3  snapshot_hash      = "sha256:" + sha256(canonical_json(identity))          ← identity 含 files[].file_digest
L4  design_config_hash = "sha256:" + sha256(canonical_json({parameters, design_configuration}))
L5  config_hash        = "sha256:" + sha256(canonical_json({design_config_hash, run_overrides}))   ← run 级
```

L2 的四字段固定为 `{path, role, size_bytes, file_digest}`，**不得**把 `artifact` 混进去——`ArtifactRef` 带 `created_at`/`version`，同一内容重传就会换哈希，内容寻址随之失效。`files_digest` 写到 revision 行供列表页快速比对，不必读 manifest。

`canonical_json` 与现有 `text_bundle_digest` **完全相同**：

```python
json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
```

（`app/models/rtl_bundle.py:181-184`）。不要另写一套规范化，否则会出现"两套 canonical"的隐性不兼容。

**排序规则必须显式**：`sort_keys=True` 只保证 dict 键有序，不保证数组有序。因此 `files` 必须由服务端按 `path.casefold()` 排序后再哈希，不能沿用客户端提交顺序（`BundleTextInput.files` 的顺序是**编译顺序**，语义不同，必须在 manifest 里另存 `compile_order` 数组，且编译顺序变化时 `snapshot_hash` 必须变化——把 `compile_order` 也纳入 identity）。

### 2.4 五个哈希的职责分工

| 哈希 | 覆盖 | 用途 | 变化时机 |
|---|---|---|---|
| `snapshot_hash` | identity 全部字段（文件字节 + 树 + top + 参数 + 声明端口 + 约束 + 设计级配置） | Revision 唯一身份、binding 校验、Diff 比较 | 任何**设计级**输入变化 |
| `design_config_hash` | `{parameters, design_configuration}`（不含文件） | 回答"同文件不同设计配置"；revision 行索引、binding 冗余自证 | 换包 / 换参数 / 改 synthesis 或 formal 配置 |
| `config_hash`（run 级） | `{design_config_hash, run_overrides}` | 回答"同设计不同跑法"；Regression 分组键、幂等键 | 换 seed / timeout / 阶段开关 / 工具链 |
| `files_digest` | `files[]` 四字段 | 轻量判断"文件是否变"（列表/ Diff 前置） | 文件集合或内容变化 |
| `file_digest` | 单文件字节 | 逐文件完整性校验 | 该文件变化 |

`RunDesignBinding` 同时记录三层：`snapshot_hash` 证明"输入是哪份"、`design_config_hash` 证明"设计语义是什么配置"、`config_hash` 证明"这次怎么跑的"。

**关键推论**：同一 revision 可以用不同 `config_hash` 建任意多个 run，而 `snapshot_hash` 不变——这正是需求 §5 要的能力；反之，只要 `snapshot_hash` 变了，就不可能还是同一个 revision。

### 2.5 明确排除在 identity 之外的字段

| 字段 | 为什么排除 |
|---|---|
| `created_at` / `created_by` / `message` | 同一内容由不同人在不同时间提交，哈希必须相同（否则"幂等提交"失效，且无法跨环境复算） |
| `ArtifactRef.created_at` | ✅ `ArtifactRef` 有 `created_at` 默认值（`artifacts.py:51`），若直接 `model_dump()` 整个 ref 再哈希，结果每次不同。**必须先投影**成 `{run_id,name,version,filename,checksum,size_bytes,media_type,kind}` 八个字段再哈希 |
| `ArtifactRef.phase` / `duplicate_of` | 存储层审计字段，与内容无关 |
| `files[].artifact` / `constraints[].artifact` | 只作 manifest 定位元数据；把 ref 放进 identity 等于把 `version`/`created_at` 也纳入哈希 |
| `limits{max_files,max_source_bytes,max_total_bytes}` | 代码常量。调大限额会让全部历史 revision 的哈希"漂移"，而内容并未变 |
| `simulation` / `enabled_eda_stages` / `execution_target` / `toolchain` / `resource_profile` | run 级覆盖，属 `config_hash`（总纲 §5.5） |
| 绝对路径、宿主目录、容器名 | 跨机器不可复现（审计 §3.5 已把"路径"列为丢失信息） |
| `run_id`（真实 run） | Revision 先于 Run 存在；用保留命名空间 `design-<design_id>` 固定 |

**这是本次设计最容易出错的地方**：`ArtifactRef.model_dump(mode="json")` 会带 `created_at`、`phase`、`duplicate_of`（`artifacts.py:91-105`），任何图省事直接哈希整个 ref 的实现都会产生非确定性哈希。

### 2.6 算法演进

`schema_version` 写在 identity 内。任何字段增删/排序规则变化都必须 `schema_version += 1`，并且**旧 revision 永不重算**。查询时以 revision 行里存的 `snapshot_hash` 为准，重算只用于校验（§4.3）。若未来必须换算法，新增 `snapshot_hash_v2` 列，不做原地迁移。

---

## 3. 写入流程与不可变性

### 3.1 提交流程（字节先行，元数据单事务）

```
1. 读 Draft（服务端副本或请求体）
2. 结构校验：logical_path / _check_layout / 大小限额 / top 与 entry 一致性
   —— 必须调用 rtl_bundle.py 的现有校验，不另写
3. 逐文件 sha256 → file_digest（内存中完成，不落盘）
4. 组装 identity → 算 snapshot_hash（此时还没写任何对象）
5. 落字节：每个文件 put_bytes(run_id="design-<id>", name="file_<hash24>", ...)
   manifest put_json(name="snapshot_<hash>")  + revision.json
6. 单事务：INSERT revision 行 + UPDATE `platform_designs.head_*`（含 `draft_version` CAS）
7. 返回 {revision_id, snapshot_hash, seq, created_at}
```

**为什么字节先写**：第 5 步幂等（内容寻址 + `duplicate_of` 机制，审计 §5.2），重试不会产生新对象；而第 6 步失败时留下的是"不可达但无害"的对象，不会产生"revision 指向缺失字节"的坏状态。反过来（先写行再写字节）会产生指向空洞的权威记录，直接违反不变量 6 的精神。

**第 6 步的事务内容**：

```sql
INSERT INTO platform_design_revisions (...) VALUES (...);           -- UNIQUE(design_id, snapshot_hash)
UPDATE platform_designs
   SET head_revision_id = :new_rev, head_seq = :new_seq,
       draft_version = draft_version + 1,                            -- 提交也消耗一次 draft 版本
       updated_at = :now
 WHERE design_id = :design_id AND status = 'active'
   AND draft_version = :expected_draft_version                       -- CAS：必须与提交请求严格相等
   AND (head_seq IS NULL OR head_seq < :new_seq);
-- 影响 0 行 → 并发冲突或草稿已被改 → 回滚整事务（对象留作孤儿）→ 409
```

**为什么必须 CAS `draft_version` 而不是只比 `head_seq`**：`head_seq < :new_seq` 只能挡住"同一个新版本号被两个人同时提交"，挡不住"用户以 v42 提交后又在浏览器里改了一笔（draft 已到 v43），前端超时重试又拿 v42 提交"——第二次会把用户未看到的修改静默提交。只比 `head_seq` 时，若两次提交算出的 `new_seq` 不同（比如都基于旧快照但插入时机不同），两个事务都可能成功，因此必须把 `draft_version` 纳入同一条件，并在提交成功时单调推进它。

### 3.2 幂等提交

`UNIQUE (design_id, snapshot_hash)`：同内容二次提交必然撞唯一键。处理策略：

| 情况 | 行为 | 返回码 |
|---|---|---|
| 内容完全相同（含设计级配置） | 返回既有 revision，`created=false` | 200 |
| 内容相同但 `message`/作者不同 | 仍返回既有 revision（message 不参与哈希，后到者不覆盖） | 200 |
| 仅 `design_configuration` 变化（如改 `formal.depth`） | 新 revision（`snapshot_hash` 变，`files_digest` 不变） | 201 |
| 并发提交同一内容 | 一方 INSERT 成功，另一方回读同一行 | 201 / 200 |

**不采用"允许同内容多行"**：会让 `seq` 失去"设计演进"的含义，也会让 Diff 出现空 diff 的噪声节点。

**run 级覆盖不产生 revision**：改 `seed`/`timeout`/`waves`/`enabled_eda_stages`/`execution_target` 只影响 binding 的 `config_hash`，既不进 identity，也不应调用本提交端点（总纲 §5.5）。

### 3.3 读取校验（verify-on-read）

```
read_revision(revision_id):
  row = SELECT ... FROM platform_design_revisions WHERE design_revision_id = ?
  manifest = store.read_json(row.manifest_ref)          # 快照 manifest
  assert manifest.snapshot_hash == row.snapshot_hash     # 未被替换
  assert manifest.design_config_hash == row.design_config_hash
  assert manifest.files_digest == row.files_digest
  recomputed = sha256(canonical_json(manifest.identity))
  assert recomputed == row.snapshot_hash                 # 算法未漂移 / 内容未被改
  for f in manifest.files:
      ref = f.artifact
      assert ref.checksum == f.file_digest               # 引用未指向其它字节
  return manifest
```

字节级校验在执行期做：`store.read_bytes(ref)` 后比对 `sha256(bytes) == ref.checksum`。**失败一律 `ArtifactIntegrityError`，禁止降级为"使用现有文件"**——现有 `materialize_bundle` 已经采用"内容不同即抛错、绝不覆盖"的口径（`rtl_bundle.py:200-205`），保持一致。

现存的缺口（✅ 已核实）：`read_bundle(store, bundle)` 只做 include 校验，**不比对 checksum**（`rtl_bundle.py:130-133`）；它信任 `BundleFile.artifact.checksum`。Revision 读取路径必须补这一层。

### 3.4 不可变性的代码级证明方式

不变量"历史 revision 不得原地修改"不能只写在文档里。落地时应能以 grep 证明：

| 断言 | 证明方式 |
|---|---|
| 没有 UPDATE revision 的语句 | `grep -n "UPDATE platform_design_revisions" app/` 返回空 |
| 没有 DELETE revision 的语句 | `grep -n "DELETE FROM platform_design_revisions" app/` 返回空 |
| 没有 UPDATE binding 的语句 | 同上，针对 `platform_run_design_bindings` |
| 表上无"草稿列" | revision 表列清单里不存在 `draft_*` |

---

## 4. 与现有 `RTLBundle` 的关系

### 4.1 单向升级：bundle ⊆ snapshot

`RTLBundle.identity()` 已有 6 个字段（`rtl_bundle.py:166-174`），是 snapshot identity 的真子集。因此：

```python
# 执行期：snapshot → RTLBundle（只取执行需要的那部分）
def bundle_of(manifest, store) -> RTLBundle:
    return RTLBundle(
        top=manifest.top_module, entry_file=manifest.entry_file,
        files=tuple(BundleFile(path=f.path, role=f.role, artifact=f.artifact)
                    for f in manifest.files),
        include_dirs=manifest.include_dirs, parameters=manifest.parameters,
    )
```

`RTLBundle.consistent` 会校验"工程文件必须属于同一候选 run"（`rtl_bundle.py:154-155`）。若采用"引用 revision 命名空间"的方案（总纲 §5 选项 1），这条约束会自动成立——因为所有 blob 的 `run_id` 都是 `design-<id>`。**这是选择共享命名空间而非复制进 run 命名空间的第二个理由**。

### 4.2 不能反向：snapshot ≠ bundle

snapshot 多出 constraints / configuration / toolchain / compile_order。任何代码路径都不得把 snapshot 当作 bundle 直接塞进 `WorkflowStateV2.rtl`（State 只存 `ArtifactRef`，见 `state.py:67`）。

### 4.3 注册设计的合成 revision

`store_registered_bundle(store, run_id, root, top, entry, sources, parameters)` 已能从仓库路径生成 `RTLBundle`（`rtl_bundle.py:106-128`）。合成 revision 时：

1. 用保留命名空间 `design-<design_id>` 调它（注册设计也惰性生成 32hex `design_id`，**不另建第二套命名空间**），得到 bundle；
2. `file_digest` 取 `bundle.files[].artifact.checksum`（已是真实字节的 sha256）；
3. `design_configuration` 取 `DesignProfile` 的 `verification_package` + `parameter_values`（映射为 `parameters`）+ profile 自带的 synthesis/formal 声明；调用方的 `options` 属于 run 级，**不进 identity**；
4. `toolchain` 不进 identity，由本次 run 的 `run_overrides.toolchain` 声明（`observed=false`，`declared_versions` 留空，注册设计不知道宿主工具版本）；
5. `design_key = "registry:<name>"`，`source='registry'`。

**注意**：注册设计的 `spec_checksum`（`registry.py:95`）也应作为 `constraints[0]` 纳入 identity，否则改 `spec.yaml` 不会产生新 revision——而这会改变端口的合法集合，属于影响 EDA 结果的输入。

---

## 5. 限额、失败模式与错误码

| 场景 | 检出点 | 异常 | 是否降级 |
|---|---|---|---|
| 文件数 > 32 / 单文件 > 1 MiB / 总量 > 8 MiB | `BundleTextInput.consistent`（`rtl_bundle.py:106-115`） | `ValidationError` → API 4xx | ❌ |
| 路径含 `..`/绝对路径/保留名/大小写碰撞 | `logical_path` / `_check_layout`（`22-89`） | `ValidationError` | ❌ |
| `entry_file` 不在 source 清单 | `_check_layout:82-83` | `ValidationError` | ❌ |
| `top_module` 与规格端口不一致 | `check_bundle_interface`（`services.py:279`） | `StateContractError` | ❌ |
| 字节与 `checksum` 不符 | `read_revision` / `read_bytes` | `ArtifactIntegrityError` | ❌ |
| 同内容并发提交 | `UNIQUE(design_id, snapshot_hash)` | 捕获 `1062` → 回读 | ✅ 幂等 |
| `head_seq` 并发更新失败 | `UPDATE ... AND head_seq < ?` 影响 0 行 | `ConflictError` | ❌ |
| 对象写入成功但事务失败 | 无 | 留孤儿对象（内容寻址，可复用） | ✅ 无害 |

---

## 6. 示例：一个 FIFO revision 的最小 manifest

```json
{
  "schema_version": 1,
  "snapshot_hash": "sha256:8f14e45fceea167a5a36dedd4bea2543...",
  "files_digest": "sha256:1c7d...",
  "design_config_hash": "sha256:9e02...",
  "design_id": "3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f",
  "design_key": "fifo",
  "seq": 7,
  "parent_revision_id": "b1a2...",
  "top_module": "fifo",
  "entry_file": "rtl/fifo.sv",
  "include_dirs": ["rtl"],
  "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
  "declared_ports": [
    {"name": "clk", "direction": "input", "width": 1},
    {"name": "rst", "direction": "input", "width": 1},
    {"name": "wr_en", "direction": "input", "width": 1},
    {"name": "rd_en", "direction": "input", "width": 1},
    {"name": "din", "direction": "input", "width": 8},
    {"name": "dout", "direction": "output", "width": 8},
    {"name": "full", "direction": "output", "width": 1},
    {"name": "empty", "direction": "output", "width": 1}
  ],
  "compile_order": ["rtl/fifo.sv"],
  "files": [
    {"path": "rtl/fifo.sv", "role": "source", "size_bytes": 1840,
     "file_digest": "sha256:7d0c...",
     "artifact": {"run_id": "design-3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f",
                  "name": "file_7d0c9a1b2c3d4e5f6a7b8c9d", "version": 1,
                  "filename": "fifo.sv", "checksum": "sha256:7d0c...",
                  "size_bytes": 1840, "media_type": "text/x-systemverilog",
                  "kind": "RTL"}}
  ],
  "constraints": [
    {"name": "fifo_assertions", "kind": "sva", "digest": "sha256:2b9e...",
     "artifact": {"...": "仅 manifest 元数据，不参与哈希"}}
  ],
  "design_configuration": {
    "verification_package": "legacy",
    "synthesis": {"target": "generic", "clock_period_ns": 10},
    "formal": {"mode": "prove", "depth": 40, "tasks": ["fifo_assertions"]}
  },
  "limits": {"max_files": 32, "max_source_bytes": 1048576, "max_total_bytes": 8388608},
  "created_by": "user:alice",
  "created_at": "2026-11-25T10:12:33.412Z",
  "message": "fix full flag when count==DEPTH"
}
```

**注意**：`snapshot_hash` 覆盖的是去掉 `snapshot_hash`/`files_digest`/`design_config_hash`/`seq`/`parent_revision_id`/`created_*`/`message`/`limits`/`files[].artifact`/`constraints[].artifact` 之后的 identity。manifest 里保留这些字段是为了可读、可定位、可审计，**不参与哈希**。

**manifest 里没有 `simulation` / `toolchain` / `resource_profile`**：这些是 run 级覆盖，存在 binding 的 `run_overrides` 里（`toolchain_json` 只是 `run_overrides.toolchain` 的查询投影，不是第二个权威）。试图在 revision manifest 里给它们留字段，就会把"换 seed"变成"换设计版本"。

---

## 7. 执行期物化路径

复用 `materialize_bundle(store, directory, bundle)`（`rtl_bundle.py:185-206`）：

- 目标目录 = `directory / snapshot_hash_hex`（现有实现用 `bundle.digest`，行为一致）；
- 逐文件 `open("xb")` 独占创建；已存在且字节相同 → 跳过；不同 → `ArtifactIntegrityError`；
- 拒绝符号链接祖先（`188-192`），防止落到用户工程目录之外。

因此"同一 revision 的两次 run"会共享同一个暂存目录，天然不会出现两份字节。**但 run 之间的隔离不能靠目录**：暂存目录必须位于该 run 的 scratch 根下（`scratch_root()`，`app/runtime/workspace.py`），且容器只读挂载该目录（审计 §3.1 的 `/src` 只读挂载 + `/src/scratch` 可写）。

---

## 8. 验收断言（实现阶段直接照抄）

1. `snapshot_hash(identity)` 对同输入跨进程稳定（两次计算、两个进程一致）。
2. 修改任一文件的 1 个字节 → `file_digest` 变 → `snapshot_hash` 变。
3. 仅修改 `created_at`/`created_by`/`message` → 五个哈希均不变，提交返回既有 revision。
4. 仅修改 `parameters` → `snapshot_hash`、`design_config_hash`、`config_hash` 全变。
5. 仅修改 `simulation.seed`（run 级覆盖）→ `snapshot_hash` 与 `design_config_hash` **不变**，只有 binding 的 `config_hash` 变；逐文件 `file_digest` 不变。
6. 把 `files[]` 顺序颠倒但 `compile_order` 不变 → `files_digest` 不变（因为按 path 排序）；若 `compile_order` 也变 → `snapshot_hash` 变。
7. 篡改 MinIO 中任一 blob 的 1 个字节 → 读取 revision 抛 `ArtifactIntegrityError`，不返回数据。
8. `ArtifactRef` 的 `created_at` 不同但内容相同 → 哈希相同（证明投影正确）。
9. 仅修改 `formal.depth`（设计级）→ `snapshot_hash` 与 `design_config_hash` 都变，`files_digest` 不变，提交产生新 revision（`seq+1`）。
10. `declared_ports` 为 `null` 合法；两端一个 `null` 一个非 `null` → 结构 Diff 返回 `source: "unknown"`，不输出任何端口差异。
