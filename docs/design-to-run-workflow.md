# Design → Run 工作流设计（统一 New Run）

> 性质：🔮 架构设计 + ✅ 现状审计。未修改任何代码或 API。
> 上位文档：[`design-management-architecture.md`](./design-management-architecture.md)。
> 关联：[`run-design-binding-design.md`](./run-design-binding-design.md)（绑定字段与执行期校验）、[`canvas-persistence-design.md`](./canvas-persistence-design.md)（Draft → Revision）。

---

## 1. 需求八步 → 现有实现映射 ✅/⚠️

| # | 需求步骤 | 现有实现 | 缺口 | 落地动作 |
|---|---|---|---|---|
| 1 | 选择 Project | 企业路径由 URL 路径解析并 `_authorize`（`ResourceScope.workspace_scope`）；v2 路径无 project 概念 | v2 有 `V2RunRequest` 但没有 tenant/project/workspace | v2 保持单租户语义；用户设计 Run 走 v3 路径 |
| 2 | 选择 Design | 只有 `GET /v2/designs`（注册表，`app/api/v2/app.py:322-328`） | 用户设计无端点 | 新增 `.../designs` 列表（见 canvas 文档 §4） |
| 3 | 选择 Revision | **不存在** | 全部 | 新增 revision 列表/详情；新端点 `.../designs/{id}/runs` **必填** revision；旧 `POST /v2/runs` 可缺省，但必须显式标 `provenance_status="legacy"`（见 §7） |
| 4 | 选择验证流程 | `verification_package` + `options` + `resume.stage`（v2）；`command` + `stage` + `params`（企业） | 无"流程"对象，只有散字段，且设计级与运行级混在一起 | 拆两级：**设计级** `design_configuration{verification_package, synthesis, formal}` 进快照；**运行级** `run_overrides{simulation, enabled_eda_stages, execution_target}` 进 binding 的 `config_hash`（总纲 §5.5） |
| 5 | 校验 RTL/Top/Constraints/配置 | `_validate` → `get_design_profile` + `select_parameters`（`service.py:289-291`）；`check_bundle_interface`（`services.py:274-279`）；`preflight_isolation`（`app.py:374`） | 校验对象是"注册契约"，不是"revision 快照" | 校验改为 `revision.manifest` vs `DesignProfile` 契约；两者都要过 |
| 6 | 生成固定 Run Snapshot Binding | **不存在**（只有 `request_json` 原样落库） | 全部 | 新增 `platform_run_design_bindings`（见 binding 文档） |
| 7 | 申请资源 | 企业：`ResourceRequest` + `accept_clamp` + 租约/配额（审计 §4.5）；v2：`resource_profile` small/medium/large（`api/v2/schemas.py:102-103`） | v2 无配额概念 | v2 保持档位；企业保持 clamp 语义，二者都不得由客户端传原始容器参数 |
| 8 | 创建 Run / Stage / Job | v2：`RunRecord` + 单线程池（`service.py:278-286`）；企业：`platform_jobs` + Worker 认领 | **无 Stage 实体**；v2 无 Job 实体；企业无 Run 实体（`run_id = base_run_id or job_id`，`api/v3/execution.py:129`） | 短期：Run 以 `run_id` 字符串统一；Stage 继续留在报告里；中期再评估 |

**结论**：八步中只有 4、5、7 有真实实现，1/2/3/6/8 需要新增。因此"统一 New Run"不是接线，而是**新建一条主路径**，并让旧路径显式降级为 `legacy`。

---

## 2. 两个入口，两种默认

### 2.1 从 Canvas 发起 🔮

```
用户点击「Run this revision」
→ 前端检查：
   (a) 本地 Draft 是否 dirty？        saveState ∈ {dirty, saving, error}
   (b) 服务端 Draft 是否领先于 base_revision？  draft_version 与 base_revision 不匹配
→ 若 dirty 或有未提交修改：拦截，弹窗三选一
   ① 先保存草稿  ② 提交为新 Revision  ③ 取消
→ 只有"当前 Draft 已完整提交为 revision"时才允许以该 revision 发起 Run
```

**硬规则**：Canvas 发起 Run 时，请求体里**必须**有 `design_revision_id`；不允许"用当前内存内容直接跑"（那是现有 `inline` 路径，保留但必须标 `provenance_status="legacy"`，`reason="inline"`）。

### 2.2 从 Overview / Runs 发起 🔮

允许选择任意历史 revision。要求：

| 规则 | 理由 |
|---|---|
| revision 列表必须显示 `seq`、`snapshot_hash` 前 8 位、`created_at`、`message`、`design_config_hash` 前 8 位 | 仅显示 `seq` 无法区分"同号不同内容"（虽然 seq 唯一，但用户需要看到哈希佐证） |
| 不得默认选 head，必须显式选择 | 默认 head 会让"重跑历史版本"变成"跑最新版"，是静默错误 |
| 同一 revision 允许 N 次 Run，允许不同 `run_overrides`（`simulation` 的 seed/timeout/waves、`enabled_eda_stages`、`execution_target`） | 不变量 4 + 需求 §5 最后一条；这些只改 binding 的 `config_hash`，不改 `snapshot_hash` |
| `verification_package` **不得**在 run 级覆盖 | 它属 `design_configuration`，已进 `snapshot_hash`；换包必须先提交新 revision（总纲 §5.5、§9 R6） |

### 2.3 版本与流程的组合规则

| 组合 | 允许 | 说明 |
|---|---|---|
| 同 revision + 同 `run_overrides` | ✅ | 幂等重放（企业路径由 `request_hash` 保证，见 §4.3；v2 待补 `Idempotency-Key`） |
| 同 revision + 不同 `run_overrides` | ✅ | 新 Run，binding 的 `config_hash` 不同、`snapshot_hash` 不变；用于"同设计换 seed / 换工具链 / 只跑部分阶段" |
| 同 revision + 不同 `verification_package` | ❌ | 包在 `design_configuration` 内，已进 `snapshot_hash`；换包**必须**先提交新 revision（也就必然是新 Run），与 `services.py:504-506` 的"换包必须新建完整 run"同向 |
| 不同 revision + 同 `run_overrides` | ✅ | 回归比较的主场景（能否直接比较由 `verification_digest`/`environment` 另行判定，见 provenance §6.2） |

---

## 3. 提交前校验清单（must-pass）

顺序固定，任一步失败即 4xx/503，不落库：

| # | 校验 | 现有函数 | 失败码 |
|---|---|---|---|
| V1 | 授权：工作区级 scope + Action | `_authorize`（`api/v3/canvas.py:93`） | 403 |
| V2 | revision 存在且属于该 design + 该 scope | `read_revision` | 404 |
| V3 | `snapshot_hash` 重算一致（防篡改/算法漂移） | 快照文档 §3.3 | `ArtifactIntegrityError` → 409/500 需定档 |
| V4 | 逐文件 `artifact.checksum == file_digest` | 同上 | 同上 |
| V5 | `top_module` ∈ 文件名清单且 manifest 的 `entry_file` 属于 source | `_check_layout`（`rtl_bundle.py:68-89`） | 422 |
| V6 | 端口/参数与验证契约一致 | `check_bundle_interface`（`services.py:279`） | `StateContractError` |
| V7 | 配置合法（包/参数档位/EDA 阶段） | `V2RunRequest.resume_consistency`（`api/v2/schemas.py:117-139`）+ `select_parameters` | 422 |
| V8 | 执行环境可用（Docker/隔离） | `preflight_isolation`（`app/api/v2/app.py:374`） | 503 |
| V9 | 资源申请获批（不超硬上限 8 CPU / 16384 MiB / 3600 s） | `HARD_RESOURCE_LIMITS`（`app/scheduling/models.py`） | 409 + clamp |
| V10 | 幂等键未被不同请求占用 | `JobQueue.submit` 的 `request_hash` 比对（`queue.py:180-185`） | 409 |

**V8 的顺序很重要**：`preflight_isolation` 在 `mgr.submit` **之前**（`app.py:373-375`），所以"环境不可用"不会留下任何 run 记录。这是不变量 6 的正例，应保留。

---

## 4. 两条提交链

### 4.1 v2 链（`POST /v2/runs`）

```
preflight_isolation
→ mgr.submit(request)
   → _validate(request)                              # 注册契约 + 参数
   → run_id = new_run_id()
   → RunRecord(run_id, design, status=PENDING, request=request.model_dump(mode="json"))
   → _records.create(record)                         # ← 落库点
   → self._pool.submit(self._execute, run_id, request)  # ← 可能抛错
→ 202 RunDetailV2
```

**必须修的缺陷（不变量 6）**：`create` 与 `submit` 之间没有补偿。`ThreadPoolExecutor.submit` 在池已关闭时抛 `RuntimeError`，此时 `platform_runs` 已有一行 `PENDING`，永远不会被推进。建议：

```python
self._records.create(record)
try:
    self._futures[run_id] = self._pool.submit(self._execute, run_id, request)
except BaseException:
    self._records.mark_unstartable(run_id, reason="executor_rejected")   # 或 delete + 审计
    raise
```

`workers != 1` 已经直接抛错（审计 §6.2），说明项目接受"单实例 v2"这一前提；补偿逻辑只要覆盖"池拒绝"这一种即可，不必引入 outbox。

**binding 插入点与原子性（唯一裁决）**：`_validate` 之后、`create` 之前生成 binding 对象（纯内存），然后严格按序：

1. `_records.create(record, status=PENDING)`；
2. `INSERT platform_run_design_bindings`；
3. `_pool.submit(...)`。

任一步失败都必须把 `platform_runs` 该行置为 `ERROR`（reason=`binding_failed` / `executor_rejected`）并返回 5xx/503，**不返回 202**。不允许"先 submit 后写 binding"（执行期会读不到绑定），也不允许"只写 binding 不建 run"（`run_id` 无对应 run 即孤儿）。不变量 6 的"不产生不完整权威 Run 记录"指的就是这条链必须全成功或全部显式失败。

### 4.2 企业链（`POST /api/v3/workspaces/{t}/{p}/{w}/jobs`）

```
payload(command, stage, params, resources, accept_clamp, design_revision_id)
→ 授权 CREATE_RUN → policy.approved_payload(...) → 按 scope 回读并校验 revision
→ jobs.submit(..., payload=body, snapshot=revision)
   → 配额决策 → 同事务 INSERT platform_jobs 和 platform_run_design_bindings
→ 提交成功后写 job_queued 事件，返回 202
```

白名单不变：argv 仍由部署登记生成。首个独立企业作业以 `job_id` 作为绑定的 `run_id`，不创建 `platform_runs` 行。
队列负载由服务端附加只读引用：

```python
body["design_binding"] = {
    "design_revision_id": "...",
    "snapshot_hash": "sha256:...",
    "binding_checksum": "sha256:...",
}
```

**只三键，不内联 `inputs`**：Worker 按 `job_id + scope` 读完整绑定，复算摘要、核验快照与批准负载后才创建容器。缺绑定或校验失败分别返回 `DESIGN_BINDING_REQUIRED`、`DESIGN_BINDING_INVALID`，不会借用 `base_run_id` 的绑定。

幂等指纹包含批准负载、请求资源、版本 ID 和快照摘要；`binding_checksum` 含本次作业 ID，不纳入跨重试指纹。

### 4.3 幂等语义对照

| 链路 | 幂等键 | 哈希对象 | 同键异内容 |
|---|---|---|---|
| v2 | 无（`run_id` 每次新生成） | — | ⚠️ 重复点击会创建两个 run |
| 企业 | `Idempotency-Key`（客户端提供或服务端生成） | `bound_request_hash(批准负载, revision_id, snapshot_hash, resources)` | `409 ConflictError` |

**建议 v2 补 `Idempotency-Key`**：前端"Run"按钮双击是真实场景。可用同一套 `canonical_hash`（含 `design_revision_id` + `config_hash`），冲突时返回既有 run。

---

## 5. 失败模式与回滚

| 失败点 | 现有行为 | 目标行为 |
|---|---|---|
| 授权失败 | 403，无副作用 | 同 |
| 企业提交缺版本 / 版本不在本工作区 / 权威字节不一致 | 分别返回 `409 DESIGN_BINDING_REQUIRED` / 404 / 500，均不入队 | 同 |
| 环境不可用（`preflight_isolation`） | 503，无副作用 ✅ | 同 |
| `_records.create` 失败 | 异常上抛，无 run | 同 |
| `pool.submit` 失败 | ⚠️ 留下 PENDING run | `mark ERROR(reason=executor_rejected)` + 回滚 binding + 503；不返回 202 |
| binding 写入失败 | 企业 job 与绑定整事务回滚，返回 503；独立 v2 使用 §4.1 | 同 |
| Worker 认领前崩溃 | ⚠️ `QUEUED` 永久停留（`expire_waiting` 无调用点，审计 §4.7） | 与 binding 无关，但会掩盖"绑定是否生效"的验证；建议同批修 |
| Worker 执行中崩溃 | 容器保留（`cleanup=False`），记录停在 `RUNNING` | 同；binding 不受影响 |
| Worker 未取得绑定或绑定校验失败 | 作业 `BLOCKED`，原因是 `DESIGN_BINDING_REQUIRED` 或 `DESIGN_BINDING_INVALID`，不创建容器 | 同 |
| 证据写回时版本标签或输入摘要不一致 | 仿真证据不可信，作业 `BLOCKED/evidence_invalid` | 同 |

---

## 6. 时序图（目标态）🔮

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant W as Web (Canvas/Runs)
    participant A as API v3
    participant D as DesignService
    participant B as BindingService
    participant Q as JobQueue
    participant K as Worker
    participant S as ArtifactStore/MinIO

    U->>W: 选择 Revision v7 + 流程(enhanced-v1)
    W->>A: POST .../designs/{id}/runs {revision_id, options}
    A->>A: _authorize(workspace scope)
    A->>D: read_revision(v7) → verify-on-read
    D->>S: read manifest + 逐文件 checksum 校验
    D-->>A: manifest(snapshot_hash, design_config_hash)
    A->>B: build_binding(run_id, manifest, run_overrides)
    B-->>A: binding(binding_checksum)
    A->>Q: submit(payload+design_binding, resources)
    Q->>Q: 租约/配额/clamp → INSERT platform_jobs
    Q-->>A: job_id (或幂等复用)
    A-->>W: 202 {run_id, job_id, binding_checksum}
    K->>Q: claim(job)
    K->>B: verify_binding(run_id, payload.design_binding)
    Note over B: 回读绑定行复算 checksum，payload 只有三键无法自证
    B->>S: 按 inputs 读取字节并校验 checksum
    K->>K: 启动受管容器执行
    K->>S: 写回证据(附 revision_id + snapshot_hash)
```

---

## 7. 验收断言

1. P2-B：向企业作业接口提交时未选版本 → `409 DESIGN_BINDING_REQUIRED`，不产生 job；Canvas 按钮拦截属于目标态。
2. 用历史 revision 发起 Run → 新 `run_id`，binding 的 `snapshot_hash` 等于该 revision。
3. 同一 `Idempotency-Key` + 同 revision + 同配置 → 返回同一 `job_id`/`run_id`。
4. 同一 `Idempotency-Key` + 不同 revision → 409。
5. `pool.submit` 抛错 → 无 `PENDING` 残留（不变量 6）。
6. 修改 head revision 后重跑历史 revision → 输入字节与首次完全一致（沿用快照，不读 head）。
7. 设计级 `.../designs/{id}/runs` 仍是目标态；P2-B 已有接口是 `.../workspaces/{t}/{p}/{w}/jobs`。独立 `POST /v2/runs` 保持既有兼容语义（provenance 文档 §4.3）。
