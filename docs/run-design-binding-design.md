# Run ↔ Design Revision 绑定设计

> 性质：🔮 架构设计 + ✅ 现状审计。未修改任何代码或 DDL。
> 上位文档：[`design-management-architecture.md`](./design-management-architecture.md)。
> 关联：[`design-revision-and-snapshot-design.md`](./design-revision-and-snapshot-design.md)（哈希与快照）、[`design-to-run-workflow.md`](./design-to-run-workflow.md)（创建流程）。

本文回答：**绑定记录长什么样、存哪里、谁来校验、执行期如何保证"只读快照"**。

---

## 1. 为什么必须有独立记录

| 现有"隐式绑定" | 问题 |
|---|---|
| `platform_runs.request_json` | ①`registered` 分支不含字节；②非内容寻址；③`V2RunRequest` 契约演进后 `model_validate` 失败即 `request=None`（`service.py:644-650`），历史绑定直接丢失；④无法按 revision 反查 run |
| `WorkflowReportV2.rtl_bundle` | 事后证据，不是事前承诺；run 失败时可能不存在；且只有 RTL，没有 constraints/config/toolchain |
| `platform_jobs.request_json` | 连设计名都没有（`approved_payload` 只有 `command/stage/argv/params/workdir/mounts`） |

**判据**：绑定必须是**事前写的、不可变的、可索引的**。事后证据（report）不能替代事前承诺（binding）。

---

## 2. 绑定记录定义

```python
@dataclass(frozen=True)
class RunDesignBinding:
    run_id: str                  # PK
    scope: ResourceScope         # 派生 scope_key/tenant/project/workspace/owner
    design_id: str
    design_revision_id: str
    snapshot_hash: str           # 设计身份（内容寻址；逻辑上即 snapshot_id，不设第二列）
    design_config_hash: str      # 设计级配置摘要（从 revision 复制，便于独立自证）
    manifest_ref: ArtifactRef    # 快照 manifest 本体
    entry_file: str
    top_module: str
    inputs: tuple[BoundInput, ...]   # 逐文件：path/role/file_digest/artifact(八字段投影)
    run_overrides: RunConfigOverrides  # simulation/enabled_eda_stages/execution_target/toolchain/resource_profile/llm_mode
    # toolchain 不设独立字段：它就是 run_overrides.toolchain，落 toolchain_json 仅供查询
    config_hash: str             # run 级：canonical({design_config_hash, run_overrides})
    binding_checksum: str        # 全字段 canonical hash
    created_by: str
    created_at: datetime
```

### 2.1 `binding_checksum` 算法

```
payload = {
  "schema_version": 1,
  "run_id": ..., "design_id": ..., "design_revision_id": ...,
  "snapshot_hash": ..., "design_config_hash": ..., "config_hash": ...,
  "entry_file": ..., "top_module": ...,
  "inputs": [{"path","role","file_digest","artifact": {8 字段投影}}...],
  "run_overrides": {...},        # 已含 simulation/toolchain/阶段开关，不再另列 toolchain
}
binding_checksum = "sha256:" + sha256(canonical_json(payload))
```

`toolchain` **不单列**：它在 `run_overrides.toolchain` 内，已随 `run_overrides` 进 checksum。若同时再存一个独立 `toolchain` 键，就会出现"改列不改 JSON 也能通过 checksum"的双权威（`toolchain_json` 列只是查询投影，写入时必须等于 `run_overrides.toolchain`）。

`design_config_hash` 与 `config_hash` **两个都要进**：前者证明 revision 侧的设计级配置未被改，后者证明本次的跑法（seed/阶段/工具链）未被改。只存一个都会留下可篡改面。

`canonical_json` 与 `text_bundle_digest` 同源（`rtl_bundle.py:181-184`）。

**整份 `run_overrides` 必须落库**（`run_overrides_json`，见总纲 §4.1）：checksum 覆盖它，只存 `toolchain_json` 与 `config_hash` 时 Worker 无法复算，L2 校验会退化为“只比对一个数字”。`run_overrides_json` 存 `RunConfigOverrides.payload()`（阶段集合已排序），读取时重建对象再复算。

**binding schema v1 的覆盖边界**：`RunConfigOverrides`（总纲 §5.5）固定为 `simulation{seed, timeout_s, waves, coverage, assertions, testbench}`、`enabled_eda_stages`（sim/synth/coverage/mutation/formal）、`execution_target`、`resource_profile`、`llm_mode`、`toolchain`。`WorkflowOptionsV2` 的其余字段（`max_debug_attempts`、`coverage_policy`、`mutation_policy`、`schematic`、`backend`、`pdk_id`）尚未进入 `config_hash`，因此 **v2 对这些字段的非默认值返回 422**，而不是让两次不同跑法共享同一个 `config_hash`；让它们参与哈希需要 `BINDING_SCHEMA_VERSION=2`（并同步重算既有行的口径）。

**投影警告（同快照文档 §2.5）**：`ArtifactRef.model_dump(mode="json")` 含 `created_at`/`phase`/`duplicate_of`（`artifacts.py:91-105`），直接哈希会得到"同内容不同哈希"。必须只取 `{run_id, name, version, filename, checksum, size_bytes, media_type, kind}`。

`created_by`/`created_at`/`run_id` 是否进 checksum？——**`run_id` 进，`created_*` 不进**。理由：checksum 要能证明"这条 binding 属于这个 run 且内容未被改"，而创建人/时间属于审计字段，改动它们不应影响"输入是否一致"的判定；同时 Worker 侧需要能独立复算并比对 `run_id`。

### 2.2 `inputs` 里存 ArtifactRef 还是只存 digest

| 方案 | 优点 | 缺点 |
|---|---|---|
| 只存 `file_digest` + path | 体积小 | Worker 还要去查 revision manifest 才能定位字节，多一跳；manifest 被替换时无法自证 |
| 存完整 `ArtifactRef`（投影） | 自包含，单表即可定位字节；manifest 被篡改也能比对 | 行更大（每文件 ~300 字节，32 文件 ≈ 10 KiB，`MEDIUMTEXT` 完全够） |

**选完整投影**。绑定必须能脱离其他表独立验证——这正是"不可变承诺"的含义。

---

## 3. 存储位置裁决

| 选项 | 做法 | 裁决 |
|---|---|---|
| S1 | 只放 `platform_runs.request_json` 内 | ❌ 不可索引、可被请求契约淘汰、企业链路根本没有这一列 |
| S2 | 给 `platform_runs` 加 `design_revision_id`/`snapshot_hash`/`binding_json` 列 | ⚠️ 改既有表；`platform_runs` 是 v2 专用物化视图（审计 §1.3），企业 job 仍无处可放；且 `ALTER` 与既有迁移 checksum 语义边界冲突 |
| S3 | 独立表 `platform_run_design_bindings`（PK `run_id`） | ✅ 见总纲 §4.1 |
| S4 | 把 binding 写进 `platform_executions` | ❌ 执行 ≠ Run：一个 run 可以有多次执行（多命令、多阶段），绑定会被重复或漂移 |

**S3 的额外收益**：`KEY (design_revision_id, created_at)` 直接支撑"这个版本被跑过几次、结果如何"，是 Regression 的入口索引。

### 3.1 与 `platform_jobs` 的关系

P2-B 实现的是独立企业作业：`platform_run_design_bindings.run_id = platform_jobs.job_id`，不向 v2 的 `platform_runs` 写行。作业与绑定同事务登记。job 负载仅携带 `design_revision_id` / `snapshot_hash` / `binding_checksum`，Worker 以本 `job_id + scope` 读取权威绑定。

未来的多阶段逻辑 Run 尚未接入。即使历史作业已有 `base_run_id`，也不能借用父作业的绑定。

---

## 4. 三层校验（缺一层就不变量失效）

### L1 提交前（API 进程）

```
rev = read_revision(design_revision_id)          # 含 verify-on-read
binding = build_binding(run_id, rev, run_overrides)   # run_overrides.toolchain 已含工具链
assert binding.snapshot_hash == rev.snapshot_hash
assert binding.design_config_hash == rev.design_config_hash
assert all(f.artifact.checksum == f.file_digest for f in rev.inputs)
# 写入顺序固定：create(run, PENDING) → INSERT binding → submit
```
上面的写入顺序适用于独立 v2：若 run 行已落库而 binding 未写成，先将 run 标为 `ERROR`，再返回 5xx。企业 v3 按作用域校验已提交版本后，同一事务插入 `platform_jobs` 和绑定行；任一写入失败均回滚，不返回 202。

### L2 执行前（Worker / v2 runner）

```
claimed = queue.claim(...)                        # 受 fencing_token 保护
b3 = claimed.request["design_binding"]            # 只有三键，不是完整绑定
row = bindings.get(run_id=claimed.job_id, scope=claimed.scope)  # 企业路径
assert row.snapshot_hash == b3["snapshot_hash"]   # payload 与行一致
assert row.design_revision_id == b3["design_revision_id"]
assert recompute_checksum(row) == row.binding_checksum == b3["binding_checksum"]
# 复算用 row.run_overrides_json 重建的 RunConfigOverrides，不用 payload 里的任何值
rev = read_revision(scope=claimed.scope, revision_id=row.design_revision_id)
assert rev.snapshot_hash == row.snapshot_hash         # 不按 design.head
assert rev.design_config_hash == row.design_config_hash   # 设计级配置未被换
for f in row.inputs: verify_bytes(f.artifact)     # 逐文件 sha256
materialize(row) → 只读挂载
```

**为什么必须回读绑定行**：payload 里的 `design_binding` 只有三键，没有 `inputs`/`run_overrides`（`toolchain` 在 `run_overrides` 内），**无法独立复算** `binding_checksum`。因此 L2 的校验对象是"绑定行 + payload 中三个引用值"三者一致，而不是"payload 自证"。这也是不让客户端传 `inputs` 的直接原因。

前置失败 → 作业 `BLOCKED`，缺引用或绑定行为 `DESIGN_BINDING_REQUIRED`，内容校验不符为 `DESIGN_BINDING_INVALID`。此时容器尚未创建，不写虚构的 `execution_stopped` 事件；由 `worker_preflight` 确认本次资源租约可释放。

### L3 证据写回时

仿真证据带 `design_revision_id` + `snapshot_hash` + `binding_checksum`。归档前对照 `docker inspect` 标签，读取容器固定入口针对实际工程包写入的 `snapshot_input.sha256`，与 Worker 投影摘要比较。缺失或不一致时不允许 PASS；来源核验通过也不代替真实 `results.xml` 与工具退出状态。

**这是唯一能防住"执行期偷读最新草稿"的地方**：L2 只校验"我读的是快照"，L3 校验"我写出的结论确实基于该快照"。

---

## 5. 执行期如何做到"只读快照"

### 5.1 v2 链（进程内 + `docker run --rm`）

现状：`services.py` 通过 `bundle_for(ref)` 找到 bundle → `read_bundle` → `materialize_bundle` 到 run scratch（`bundle.digest` 子目录）→ 把绝对路径传给 cocotb runner / verilator adapter。

目标改动（最小）：

1. `bundle_for` 的输入从"本次 run 的 `rtl_bundle_*` Artifact"改为"binding 的 `inputs`"；
2. `read_bundle` 增加 checksum 比对（当前缺失，`rtl_bundle.py:130-133`）；
3. `materialize_bundle` 目标目录改为 `snapshot_hash`（现为 `bundle.digest`，值本来相同，语义更清晰）；
4. **删除** `registered` 分支的"执行时读仓库"路径（`nodes.py:152-156` 之外的 `read_repository_file` 调用），改为读 revision 字节。

注意：`isolated` 容器参数 `--mount ...:/src:ro` + `--network=none` + `--cap-drop=ALL` 等已经存在（`app/runtime/isolation.py:276-299`），不需要改隔离层，只改"喂什么进去"。

### 5.2 企业链（宿主 Worker + 受管容器）

`PreparedJobExecutor` 在容器创建前验绑定并使用两个独立工作区：

| 项 | P2-B 行为 |
|---|---|
| 设计输入 | 已验证快照投影写至 `inputs.path/<snapshot_hash>/bundle.json`；仅该目录只读挂载为 `/src/design` |
| 写入范围 | 独立 `workspace.path` 挂载为可写 `/src/scratch`，不存在访问同一输入文件的可写别名 |
| 登记测试 | `/src/app`、`/src/examples` 继续只读挂载；登记仿真使用版本 RTL 与服务端 `legacy` visible 测试，不读取仓库 golden RTL 作为替代 |
| 校验时机 | 创建前核验绑定及批准请求；`create` 后、`start` 前通过 inspect 检查绑定标签；证据写回前再核对标签和输入摘要 |
| 容器标签 | 在 job/attempt/fencing/scope 标签之外追加 `cda.design_revision`、`cda.snapshot_hash`、`cda.binding_checksum` |

---

## 6. Toolchain Profile

### 6.1 定义

```json
{
  "execution_target": "default@verilator",
  "tool_bindings_digest": "sha256:...",
  "declared_versions": {"verilator": "5.x", "cocotb": "1.9", "sby": null},
  "observed": false
}
```

`verification_package` **不在这里**：它属 `design_configuration`（设计级），已进 `snapshot_hash`；工具链里再存一份就会产生第三个权威。

### 6.2 `observed` 的诚实语义 ⚠️

✅ 已核实：`EnvironmentIdentity` 的 `isolation` 默认 `"unknown"`、`evidence=None`、`complete` 需同时具备 `platform`/`tools`/`python_packages_checksum`/`evidence`（`app/workflow/v2/dependencies.py:72-123`），而 v2 API 路径**从不注入** `environment`，因此 manifest 恒为 `ENVIRONMENT_UNKNOWN`（审计 §3.4）。

因此：

- `toolchain.observed=false` 表示"这是**声明**的工具链，不是实测"；
- 不得因为 `execution_target` 写了 `verilator@5.x` 就在 UI 上显示"已使用 Verilator 5.x"；
- 只有企业链路（容器内实测 + `verify_observed`）才可以把 `observed=true` 并可附带 `environment.evidence` 的 ArtifactRef。

**这条直接对应红线 1/2 的精神**：不伪造执行事实。

### 6.3 `tool_bindings_digest`

来自 `platform_tool_bindings`（审计 §1.2 的 registry 三表之一）。算法：按 `(tool_key, slot)` 排序后 canonical hash，只取影响执行的字段（命令、镜像、参数 schema 版本），不含健康状态与更新时间——否则健康探测会让同一 revision 的 `snapshot_hash` 漂移。

---

## 7. `config_hash` 的用途

本章的 `config_hash` 专指 **binding 行上的 run 级哈希** `canonical({design_config_hash, run_overrides})`；revision 行上的是 `design_config_hash`，两者不可混用（总纲 §5.5）。

| 用途 | 说明 |
|---|---|
| 区分"同文件不同跑法" | 同 `snapshot_hash` + 不同 `config_hash` = 合法的新 Run（换 seed / 换工具链 / 换阶段开关；**不含换包**，包属设计级） |
| Regression 分组 | 只有 `config_hash` 相同的两个 run 才可直接比较结果；否则必须标注"配置不同，不可直接比较"（还需 `verification_digest` 与 `environment` 同时满足，见 provenance §6.2） |
| 幂等键 | v2 补 `Idempotency-Key` 时，`(design_revision_id, config_hash)` 是最自然的键 |

**不把 `config_hash` 当 revision 身份**：它不含文件，无法单独证明"跑的是哪份 RTL"。

---

## 8. 与 `JobSubmitRequest` / `approved_payload` 的具体接线

企业 API 在批准命令后，按工作区校验 `design_revision_id`，并把已验证的 `RevisionSnapshot` 交给 `JobQueue.submit`。队列生成 `job_id`，以此构造绑定，在同一事务中登记两条记录。`design_binding` 不用于构造命令，客户端不能提交或改写它。

1. `JobSubmitRequest` 增加 `design_revision_id: str | None`（**不接受** `snapshot_hash`/`binding_checksum`/`inputs` 等字段）；
2. `design_binding` **只三键**，不内联 `inputs`；`inputs` 只存绑定行，由 Worker 按 `job_id + scope` 读出（§4 L2）。客户端传 `snapshot_hash`/`binding_checksum`/`inputs` 一律 422；
3. 登记仿真用绑定 RTL 替换执行时读取的 golden RTL，保持登记的验证包与编译参数，不接受请求级参数覆盖。

---

## 9. 不变量映射

| 不变量 | 由哪一层保证 |
|---|---|
| 1. Run 绑定且只绑定一个 Revision | 表 PK=`run_id`；L1 校验 |
| 2. Canvas 修改不影响已建 Run | 执行只读 binding/快照；删除 `registered` 的仓库读取路径 |
| 5. 正式 Artifact 可追溯 Revision | L3 写回时注入 `snapshot_hash`；`WorkflowReportV2` 增加字段（见 provenance 文档） |
| 9. 历史 Revision 重跑必须新建 Run | 重跑入口只接受 `revision_id`，服务端生成新 `run_id` 与新 binding |
| 10. Manifest 必须含 Revision 身份与 Snapshot Hash | revision manifest 自带；run 侧 report/manifest 引用 binding |

---

## 10. 失败码

| 场景 | 错误 | HTTP | Job outcome |
|---|---|---|---|
| 提交未选版本 | `DESIGN_BINDING_REQUIRED` | 409 | 不创建 job |
| revision 不存在或不在请求作用域 | `RESOURCE_NOT_FOUND` | 404 | 不创建 job |
| 提交时发现权威字节被改 | `ARTIFACT_INTEGRITY_ERROR` | 500 | 不创建 job |
| 绑定写入失败 | `STORAGE_BACKEND_ERROR` | 503 | 整事务回滚 |
| Worker 未找到绑定引用或行 | `DESIGN_BINDING_REQUIRED` | — | `BLOCKED` |
| Worker 校验绑定引用、批准负载或快照不符 | `DESIGN_BINDING_INVALID` | — | `BLOCKED` |
| Worker 无法写出版本工程投影 | `DESIGN_INPUT_UNAVAILABLE` | — | `BLOCKED` |
| 工具缺版本但声明了 `observed=true` | `ToolNotInstalledError` | 409 | `NOT_INSTALLED` |
| 环境隔离不可用 | 现有 `preflight_isolation` | 503 | 不创建 job |

**不要**把"绑定校验失败"映射为 `NOT_INSTALLED`/`UNSUPPORTED`——那会让 UI 显示"工具没装"，掩盖真实原因（红线 2 的可观测面）。

---

## 11. 验收断言

1. `binding_checksum` 对同一 binding 跨进程稳定；改动任一 `inputs[].file_digest` 即变化。
2. 修改 `ArtifactRef.created_at` 不影响 `binding_checksum`（投影正确）。
3. 同一 revision 创建两个 run → 两行 binding，`inputs` 逐字节相同，`run_id` 不同（采用总纲 §5 选项 1，共享 `design-<design_id>` 命名空间，因此 ArtifactRef 的 `run_id` 也相同）。
4. 修改设计 head 后重跑旧 revision → 快照字节不变，`snapshot_hash` 相同。
5. 篡改 payload 中 `snapshot_hash` → Worker 在启动容器前拒绝（容器未创建）。
6. 容器标签含 `cda.snapshot_hash`，`docker inspect` 可直接得到版本号。
7. 多阶段 Run 接入后的扩展验收：同一逻辑 Run 的 job 均应继承相同 `snapshot_hash`；P2-B 不开放该调度入口。
