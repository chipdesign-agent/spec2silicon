# Execution Infrastructure Audit

> 只读审计文档。不修改任何代码。
> 审计时间：2026-12-09
> 审计范围：ExecutionProvider、Sandbox Controller、Capability Registry、数据持久化、并发/故障处理

---

## 1. ExecutionProvider 审计

### 1.1 现有实现

| 组件 | 文件 | 行数 |
|---|---|---|
| Protocol + 模型 | `app/tools/eda/execution_provider.py` | 467 |
| LocalProvider | 同上 | — |
| RemoteProvider | 同上 | — |
| resolve_provider() | 同上 | — |
| 测试 | `tests/unit/test_execution_provider.py` | 274 |

### 1.2 Protocol 定义

```python
class ExecutionProvider(Protocol):
    provider_kind: str
    def probe_tool(self, tool_name: str) -> ToolProbeResult: ...
    def submit(self, request: ExecutionRequest) -> ExecutionHandle: ...
    def query(self, handle: ExecutionHandle) -> ExecutionStatus: ...
    def cancel(self, handle: ExecutionHandle) -> bool: ...
    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs: ...
```

### 1.3 已有能力

- ✅ Protocol 接口清晰，5 个操作覆盖完整生命周期
- ✅ LocalExecutionProvider 封装 ProcessExecutor（白名单命令）
- ✅ RemoteExecutionProvider 封装 McpBridgeAdapter（MCP 桥）
- ✅ ExecutionRequest 包含输入文件、命令 key、超时
- ✅ ExecutionHandle 可序列化（Pydantic BaseModel）
- ✅ ExecutionState 枚举覆盖 9 种状态
- ✅ resolve_provider() 根据配置选择本地/远程
- ✅ ToolProbeResult 统一封装 probe.py 的 ProbeItem

### 1.4 缺失能力

| 缺失项 | 严重度 | 说明 |
|---|---|---|
| 无 ManagedProvider | **高** | 不通过 HostSandboxController 创建受管容器 |
| 无 Environment 绑定 | **高** | ExecutionRequest 不指定运行环境（镜像、工具链） |
| 无 Resource Profile 注入 | **中** | 不能按请求选择资源档位 |
| 无 Security Profile 注入 | **中** | 不能按请求选择安全策略 |
| LocalProvider 内存缓存 | **中** | `_results` dict 进程重启即丢失 |
| RemoteProvider 内存缓存 | **中** | `_jobs` dict 进程重启即丢失 |
| ExecutionHandle 含私有属性 | **低** | `_local_result` 不参与序列化但影响模型完整性 |
| RemoteProvider fencing_token 硬编码 | **高** | 固定为 1，未接入调度层的单调递增 token |
| 无 Runtime Adapter 抽象 | **中** | Docker 专有逻辑散落在 isolation.py 和 controller.py |

### 1.5 与 Sandbox Controller 的关系

**当前状态：完全断开。**

- ExecutionProvider 不知道 Sandbox Controller 的存在
- Sandbox Controller 不知道 ExecutionProvider 的存在
- FPGA/ASIC Runner 使用 ExecutionProvider，但不使用 Sandbox
- ManagedDockerExecutor 使用 Sandbox Controller，但不使用 ExecutionProvider
- 两套执行路径并行存在，没有统一入口

```
当前：
Runner → ExecutionProvider → ProcessExecutor (本地) / McpBridgeAdapter (远程)
Worker → ManagedDockerExecutor → HostSandboxController → Docker

期望：
Runner → ExecutionProvider → Runtime Adapter → Docker / gVisor / Remote
Worker → ExecutionProvider → Runtime Adapter → Docker / gVisor / Remote
```

---

## 2. Sandbox Controller 审计

### 2.1 现有实现

| 组件 | 文件 | 行数 |
|---|---|---|
| HostSandboxController | `app/sandbox/controller.py` | 765 |
| ContainerSpec / ContainerRef | `app/sandbox/models.py` | 317 |
| 资源配额 | `app/sandbox/limits.py` | 88 |
| 执行记录 | `app/sandbox/storage.py` | 454 |
| 受管执行器 | `app/sandbox/executor.py` | 439 |

### 2.2 已有能力

**容器生命周期：**
- ✅ 镜像解析与 digest 固定（`resolve_image`）
- ✅ 镜像拉取（有界重试，仅网络故障）
- ✅ 容器创建（`docker create`，带完整安全参数）
- ✅ 容器启动（`docker start`）
- ✅ 启动后资源核对（`verify_observed`）
- ✅ 资源采样（`docker stats`，2s 间隔）
- ✅ 日志采集（`docker logs`，有界 64 MiB）
- ✅ 停止（TERM → 10s → KILL → 确认）
- ✅ 删除（先确认退出，再 `docker rm -v`）
- ✅ 配额管理（最多 3 个受管容器，硬上限 32）
- ✅ 自动回收（已退出容器静置 60s 后回收）
- ✅ 孤儿发现（`recoverable_orphans`）
- ✅ 回收操作（`reclaim`，支持 include_running）

**安全策略（硬编码在 whitelist.py 的 docker.create 中）：**
- ✅ `--read-only`（根文件系统只读）
- ✅ `--network=none`（完全断网）
- ✅ `--cap-drop=ALL`（删除所有 Linux capabilities）
- ✅ `--security-opt=no-new-privileges`（禁止提权）
- ✅ `--tmpfs=/tmp:rw,noexec,nosuid,size=64m`（受限临时存储）
- ✅ `--user=uid:gid`（非 root 运行）
- ✅ `--cpus` / `--memory` / `--pids-limit`（资源上限）
- ✅ 挂载白名单（只接受 ContainerSpec 中声明的挂载）

### 2.3 缺失能力

| 缺失项 | 严重度 | 说明 |
|---|---|---|
| 无 memory swap 限制 | **中** | 未设置 `--memory-swap`，容器可能用 swap 绕过内存限制 |
| 无 seccomp profile | **中** | 依赖 Docker 默认 seccomp，未自定义安全策略 |
| 无 AppArmor/SELinux profile | **低** | 未指定，依赖系统默认 |
| 无磁盘配额 | **中** | `--read-only` 不限制 tmpfs 外的写入；无 inode 限制 |
| 无输出文件数量/大小限制 | **低** | 容器内可产生无限小文件 |
| 无设备访问显式拒绝 | **低** | 未使用 `--device-cgroup-rule` 或 `--device` 显式控制 |
| 无 user namespace remapping | **低** | 依赖 Docker daemon 配置，非容器级控制 |
| 无 Runtime Adapter 抽象 | **中** | 直接调用 Docker CLI，无法替换为 gVisor/Firecracker |
| 无 Environment 概念 | **高** | 镜像由部署配置固定，不能按任务选择不同环境 |
| 无 SandboxInstance 模型 | **高** | 容器是匿名的，不与执行实例一一对应 |
| 无 Lease/Heartbeat | **高** | 容器级别没有租约，靠 Worker 级别租约间接管理 |

### 2.4 安全审计结论

**当前安全姿态良好**，核心隔离机制（只读、断网、禁提权、资源上限）全部就位。

主要差距：
1. `--memory-swap` 未设置等于 `--memory`，容器可通过 swap 绕过内存限制
2. 无 seccomp 自定义 profile，依赖 Docker 默认（已较好但非最严）
3. 无磁盘配额，`--read-only` 只保护根文件系统，tmpfs 和 bind mount 不受限

---

## 3. Capability Registry 审计

### 3.1 现有实现

| 组件 | 文件 | 行数 |
|---|---|---|
| Capability Registry | `app/tools/eda/capability.py` | 206 |
| 工具登记 | `app/tools/eda/tool_registrations.py` | 478 |
| 综合 Profile | `app/tools/eda/synthesis_profiles.py` | 93 |
| 仿真 Profile | `app/tools/eda/profiles.py` | 247 |

### 3.2 已有能力

- ✅ 13 个工具登记（4 开源 + 9 商业）
- ✅ 按 stage / target / category 查找
- ✅ 四层事实模型（declared → probed → runnable → licensed）
- ✅ ToolCapability 描述输入/输出/约束
- ✅ 与 SynthesisProfile / SimulatorProfile 共存

### 3.3 缺失能力

| 缺失项 | 严重度 | 说明 |
|---|---|---|
| 无 Environment 概念 | **高** | Capability 描述工具能做什么，不描述在哪里运行 |
| 无 Toolchain Manifest | **高** | 不知道一个环境里具体装了哪些工具的哪些版本 |
| 无 Capability → Environment 映射 | **高** | 不能回答"这个 Capability 当前由哪个环境提供" |
| 无工具版本约束 | **中** | ToolRegistration 有 minimum_version 但未与探测联动 |
| 无工具依赖声明 | **中** | 不知道 OpenROAD 需要 Yosys 先产出 netlist |
| 全局单例 | **低** | `_registry` 全局变量，测试需要 `reset_registry()` |

### 3.4 Capability 与 Environment 的关系

```
当前：
ToolRegistration → 声明能力（stage, target, inputs, outputs）
ToolProbe        → 探测工具是否可用
                 → 两者之间无关联

期望：
ToolRegistration → 声明能力
Environment      → 声明运行环境（镜像、工具链版本）
                 → Environment 包含哪些 Capability
                 → Capability 由哪些 Environment 提供
```

---

## 4. 数据持久化审计

### 4.1 现有存储

| 存储 | 后端 | 关键表/桶 | 文件 |
|---|---|---|---|
| 执行记录 | MySQL | `platform_executions` | `app/sandbox/storage.py` |
| 作业队列 | MySQL | `platform_jobs` | `app/scheduling/queue.py` |
| Worker 租约 | MySQL | `platform_worker_leases` | `app/scheduling/leases.py` |
| 调度租约 | MySQL | `platform_leases` | `app/scheduling/leases.py` |
| 资源采样 | MySQL | `platform_metrics_samples` | `app/sandbox/storage.py` |
| 仿真结果 | MySQL | `platform_simulation_results` | `app/sandbox/storage.py` |
| Artifact | MinIO + MySQL 索引 | `ArtifactRef` | `app/storage/artifact_store.py` |
| 回归历史 | SQLite | `run`, `batch`, `baseline` | `app/persistence/regression_store.py` |
| 设置/Provider | MySQL | 多表 | `app/settings/` |

### 4.2 已有模型

**ExecutionRecord**（MySQL `platform_executions`）：
- execution_id, job_id, attempt, fencing_token
- scope_key, tenant_id, project_id, workspace_id
- owner_subject, subject, stage
- container_id, container_name, image_reference, image_id
- state, exit_code, failure_class, oom_killed
- approved_cpus, approved_memory_mib, observed_cpus, observed_memory_mib
- log_ref, started_at, finished_at

**JobRecord**（MySQL `platform_jobs`）：
- job_id, scope, subject, idempotency_key
- request_hash, request, state, outcome, reason
- priority, requested, approved, clamped
- attempt, fencing_token, worker_id, host_id
- queued_at, deadline_at, started_at, finished_at

### 4.3 缺失模型

| 缺失模型 | 严重度 | 说明 |
|---|---|---|
| **ExecutionEnvironment** | **高** | 无环境实体（镜像 + 工具链 + 能力绑定） |
| **SandboxInstance** | **高** | 无独立实例模型，容器 ID 只是 execution 的一个字段 |
| **SandboxLease** | **高** | 无容器级租约，只有 Worker 级租约 |
| **ResourceProfile** | **中** | 资源档位硬编码在 `resources.py`，不是数据库实体 |
| **SecurityProfile** | **中** | 安全策略硬编码在 whitelist.py，不是可配置实体 |
| **ToolchainManifest** | **中** | 无工具链清单，镜像 digest 是唯一标识 |
| **EnvironmentVersion** | **中** | 无环境版本管理 |

### 4.4 数据流完整性

```
当前数据流：
Job → Claim → Attempt → Execution → Container
  ↓                                    ↓
MySQL                              Docker (容器 ID)
  ↓                                    ↓
JobRecord ←── fencing_token ──→ ContainerSpec
                                (job_id, attempt, fencing_token)

缺失：
- Execution 与 Environment 无关联
- Container 与 SandboxInstance 无对应
- 无 Environment 版本追溯
```

---

## 5. 并发与故障处理审计

### 5.1 已有机制

**Worker 租约：**
- ✅ Worker 注册（`WorkerLeaseStore.register`）
- ✅ 心跳（10s 间隔，60s TTL）
- ✅ 租约过期标记 LOST，不直接释放配额
- ✅ 心跳失败后不再领取新作业

**Fencing Token：**
- ✅ Job 级 fencing_token 单调递增
- ✅ ExecutionStore 所有写回校验 fencing_token
- ✅ 旧 fencing 写回被拒绝（`ConflictError`）
- ✅ 容器名包含 fencing_token（`cda-<job>-a<attempt>-f<fencing>`）
- ✅ 容器标签包含 fencing_token（`LABEL_FENCING`）

**作业领取：**
- ✅ 数据库行锁（`FOR UPDATE`）
- ✅ 幂等键防重复提交
- ✅ 排队超时自动标记
- ✅ 资源配额校验（CPU/内存/并发）

**容器生命周期：**
- ✅ 创建前配额检查（`_ensure_capacity`）
- ✅ 启动后资源核对（`verify_observed`）
- ✅ 超时后主动停止（`deadline` 检查）
- ✅ 停止确认后才收口（`stop_confirmed_by`）
- ✅ 清理失败只 warning 不阻塞

### 5.2 缺失机制

| 缺失项 | 严重度 | 说明 |
|---|---|---|
| **容器级 Lease** | **高** | Worker 崩溃后，容器仍在运行，无独立租约追踪 |
| **SandboxInstance 状态机** | **高** | 无 PENDING→PROVISIONING→READY→RUNNING→... 形式化状态机 |
| **孤儿容器自动回收** | **中** | `recoverable_orphans` 存在但需要外部调用，无定时任务 |
| **Heartbeat for Sandbox** | **中** | 容器本身不发心跳，靠 Worker 轮询 `docker inspect` |
| **跨 Worker 容器对账** | **中** | Worker A 创建的容器，Worker B 无法管理（无共享状态） |
| **优雅降级** | **低** | Worker 崩溃后，租约过期→LOST，但容器需等下一次 `_ensure_capacity` 回收 |
| **Attempt 1 恢复后防覆盖** | **中** | fencing_token 在 job 级防护，但 ExecutionProvider 层无防护 |

### 5.3 故障场景分析

**场景 1：Worker 崩溃（OOM/Kill）**
```
1. Worker 正在执行 Job A，Attempt 1，fencing_token=100
2. Worker 进程被杀
3. 容器仍在运行（docker 不关心 Worker 死活）
4. 60s 后 Worker 租约过期，标记 LOST
5. 调度器将 Job A 重新排队
6. Worker B 领取 Job A，Attempt 2，fencing_token=101
7. _ensure_capacity() 发现旧容器 → 回收 → 创建新容器
8. ✅ 旧容器被回收，新容器创建
9. ⚠️ 但如果旧容器还没退出（还在运行），回收会先 stop → 可能丢失日志
```

**场景 2：旧 Attempt 恢复**
```
1. Attempt 1 (fencing=100) 的容器因网络分区与 Worker 断开
2. Worker 认为超时，Attempt 2 (fencing=101) 接管
3. Attempt 1 的容器实际还在运行
4. Attempt 1 的容器尝试提交结果
5. ✅ ExecutionStore.finish() 校验 fencing_token → 拒绝
6. ✅ SimulationResultStore.save() 校验 fencing_token → 拒绝
7. ⚠️ 但 ExecutionProvider 层无 fencing 校验
```

**场景 3：Docker daemon 重启**
```
1. 宿主机 Docker daemon 重启
2. 所有运行中容器被停止
3. Worker 轮询发现容器状态变为 exited
4. Worker 标记执行失败
5. ⚠️ 但 Worker 本身可能也受影响（如果也在同一宿主）
```

---

## 6. 总结：已有 vs 缺失

### 6.1 已有能力（不需要重新实现）

| 能力 | 实现位置 |
|---|---|
| ExecutionProvider Protocol | `execution_provider.py` |
| Local/Remote Provider | `execution_provider.py` |
| Docker 容器创建/启动/停止/删除 | `controller.py` |
| 安全参数硬编码 | `whitelist.py` docker.create |
| 镜像 digest 固定 | `controller.py` resolve_image |
| 资源配额（CPU/内存/PID） | `resources.py` + `ContainerSpec` |
| Worker 租约 + 心跳 | `leases.py` WorkerLeaseStore |
| Job 级 Fencing Token | `leases.py` + `storage.py` |
| 容器配额管理 | `limits.py` + `controller.py` |
| 孤儿容器发现 | `controller.py` recoverable_orphans |
| 自动回收已退出容器 | `controller.py` _ensure_capacity |
| 执行记录持久化 | `storage.py` ExecutionStore |
| 资源采样持久化 | `storage.py` MetricsStore |
| 失败分类 | `models.py` classify_failure |
| Artifact 持久化 | `artifact_store.py` |
| 回归管理 | `regression_store.py` |
| Capability Registry | `capability.py` + `tool_registrations.py` |
| Implementation Flow | `flow_definition.py` + `builtin_flows.py` |

### 6.2 缺失能力（需要新增）

| 缺失 | 优先级 | 建议实现 |
|---|---|---|
| **ExecutionEnvironment 模型** | P0 | 新数据库表 + Pydantic 模型 |
| **ToolchainManifest** | P0 | 环境内工具版本清单 |
| **ResourceProfile 实体** | P1 | 从硬编码提升为可配置实体 |
| **SecurityProfile 实体** | P1 | 从硬编码提升为可配置实体 |
| **SandboxInstance 模型** | P0 | 容器实例的独立状态机 |
| **SandboxLease** | P0 | 容器级租约 + 心跳 |
| **ManagedExecutionProvider** | P0 | 通过 Sandbox Controller 执行的 Provider |
| **Runtime Adapter 接口** | P1 | 隔离 Docker 专有逻辑 |
| **Cleanup Manager** | P1 | 定时孤儿回收 + 过期租约清理 |
| **memory-swap 限制** | P1 | 安全加固 |
| **seccomp profile** | P2 | 安全加固 |
| **磁盘配额** | P2 | 安全加固 |
| **Environment ↔ Capability 映射** | P1 | Registry 扩展 |

### 6.3 需要修改的文件

| 文件 | 修改内容 |
|---|---|
| `app/tools/eda/execution_provider.py` | 新增 ManagedProvider |
| `app/sandbox/controller.py` | 提取 Runtime Adapter 接口 |
| `app/sandbox/models.py` | 新增 SandboxInstance 状态机 |
| `app/sandbox/storage.py` | 新增 instance/lease 表操作 |
| `app/sandbox/executor.py` | 接入 SandboxInstance |
| `app/scheduling/leases.py` | 新增 SandboxLeaseStore |
| `app/runtime/whitelist.py` | 安全参数加固 |
| `app/runtime/resources.py` | ResourceProfile 实体化 |
| `app/tools/eda/capability.py` | Environment 映射 |

### 6.4 需要新增的文件

| 文件 | 职责 |
|---|---|
| `app/sandbox/environment.py` | ExecutionEnvironment + ToolchainManifest |
| `app/sandbox/instance.py` | SandboxInstance 状态机 |
| `app/sandbox/security.py` | SecurityProfile 模型 |
| `app/sandbox/runtime_adapter.py` | Runtime Adapter Protocol + DockerRuntime |
| `app/sandbox/cleanup.py` | Cleanup Manager |
| `app/persistence/environment_store.py` | Environment MySQL 存储 |
| `app/persistence/instance_store.py` | SandboxInstance MySQL 存储 |

### 6.5 数据模型变化

**新增 MySQL 表：**
- `execution_environments` — 环境注册
- `environment_versions` — 环境版本管理
- `toolchain_manifests` — 工具链清单
- `sandbox_instances` — 容器实例状态机
- `sandbox_leases` — 容器级租约
- `resource_profiles` — 资源配置（从硬编码迁移）
- `security_profiles` — 安全策略（从硬编码迁移）

**不修改现有表：**
- `platform_executions` — 保持不变，新增 environment_id 列（向后兼容）
- `platform_jobs` — 保持不变
- `platform_worker_leases` — 保持不变

### 6.6 兼容性风险

| 风险 | 缓解措施 |
|---|---|
| 新增表需要 MySQL 迁移 | 使用现有 `PlatformDatabase` 迁移框架 |
| ExecutionProvider 新增 ManagedProvider | 不修改现有 Protocol，新增实现类 |
| Controller 提取 Runtime Adapter | 现有 Docker 逻辑保持不变，只提取接口 |
| ResourceProfile 实体化 | 保留现有环境变量接口，实体为可选增强 |
| 新增 sandbox_instances 表 | 不影响现有 platform_executions |

### 6.7 潜在重复抽象风险

| 现有抽象 | 新增不能重复 |
|---|---|
| `ExecutionProvider` Protocol | 不能再造一个 `RuntimeInterface` |
| `ContainerSpec` | 不能再造一个 `InstanceSpec` |
| `WorkerLeaseStore` | 扩展而非新建 `SandboxLeaseStore` |
| `ExecutionStore` | 扩展而非新建 `InstanceStore` |
| `ResourceTier` / `ResourceRequest` | 扩展为 `ResourceProfile` 实体 |
| `CapabilityRegistry` | 扩展 Environment 映射，不新建 Registry |

## 7. Phase 2C 删除前核查（2026-12-12）

按"A 级历史实现清理"授权先做删除前核查。**本轮删除 0 个文件**：审计 §10 的 A 级 4,727 行在当前工作树下几乎全部不成立，逐项证据如下（全部实测，非阅读推断）。

### 7.1 可达性重算（当前工作树）

`scratch/tools/audit_phase2_islands_v3.py` 重跑：**48 岛 / 9,747 行**（审计时 51 / 10,907）。减少的 3 岛 / 1,160 行正是 2b-1 的连带效应——`app.persistence.execution_infra_store` 被 `app/api/v3/implementation.py` 接线后，它 import 的 `app.sandbox.instance`(249) 与 `app.sandbox.leases`(443) 一起变成**生产可达（5 root）**。

### 7.2 逐项判定

| 项 | 审计判定 | 本轮核查结论 | 证据 |
|---|---|---|---|
| **A1** K1 全簇 1,687 行 | A 级可删 | **不可删**（须拆开看） | `instance`/`leases` 已被接线的 A3 拖活；`lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor`（1,013 行）虽不可达，但被 B2 `app.tools.eda.managed_provider` import（`SandboxLifecycleManager` / `LifecycleError`），删则 B2 必然 ImportError |
| **A2** K2 全簇 1,420 行 | A 级可删 | **不删**（既有裁决） | 用户已裁决"`execution_infra_store` 与 `app/k8s/*` 都是为沙箱管理写的，不删" |
| **A3** `execution_infra_store` 448 行 | A 级可删 | **不删**（已接线） | 2b-1 已把 `EnvironmentStore` 接进 `/api/v3/implementation/environments*`，它不再是死码 |
| **A4** `run_query` + `run_projection` 801 行 | A 级可删 | **不删**（显式决策保留） | `docs/decisions.md` P14："保留 `RunProjection`、`RunQueryService`、统一授权读取与 `EnterpriseRunSource`"；`scratch/tools/user_constraints.md` 记录同一句用户约束原话 |
| **A5-a** `app.security.bootstrap` 147 行 | A 级可删 | **不删**（运维入口） | docstring 自述"这是正式模块，不是一次性脚本；由部署方在受控环境调用一次"；带 `CDA_PLATFORM_BOOTSTRAP_ADMINS` 白名单门禁；OIDC 部署的首个租户/管理员只能靠它 |
| **A5-b** `app.tools.eda.cli` 172 行 | A 级可删 | **不删**（装配现役模块） | 0 导入方且无 `__main__` 入口，但它装配 `sby`/`openroad`/`yosys`/`schematic`/`probe` 这些现役或在建的 EDA 模块，与 B3/B4 同属"先建后用" |
| **A5-c** `app.tools.eda.waveform` 28 行 | A 级可删 | **不删**（计划交付物） | `docs/plan-extended-phases.md` §11.2 把它列为波形采集交付物（`WaveformRef`） |
| **A5-d** `app.api.v2.store` 24 行 | A 级可删 | **暂不删**（待澄清） | 0 导入方的兼容 shim，但它所在的 `app/api/v2/` 包在 HEAD 中**实际存在 6 个源文件**（见 7.3），与"阶段 4b 已删除"的记录矛盾 |

动态导入核查：全仓唯一的 `__import__` 出现在 `app/persistence/execution_infra_store.py:430-431`（`datetime` / `uuid`），与任何 A 级候选无关——**无动态引用**。

### 7.3 顺带查出的记录矛盾（不在本轮处置范围）

`git ls-files` 显示 `app/api/v2/`（`__init__`/`app`/`runner`/`schemas`/`service`/`store`）与 `app/workflow/v2/`（18 个文件）**都在 HEAD 中被跟踪且工作树无修改**；`git log` 显示它们最后修改于 `eab8047 phase-6` / `d3bfa56 feat: IDE v1 双画布全链路`。而 `PROGRESS.md` / `BLOCKERS.md` 记录"阶段 4b（2026-12-01）删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件"。

可达性脚本把 `app/api/*/app.py` 一律当 root，因此 `app.api.v2.app` 的依赖闭包全部"可达"、不计入岛——这解释了审计 §3 为什么只把 `api.v2.store` 列为零导入方。**该矛盾需要先澄清（记录超前于代码，还是删除发生在另一分支），才能判断 v2 源码是否属于本轮清理范围。**

### 7.4 需要裁决才能继续的三项

1. **A1 的 1,013 行**：删 `lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor` 必须同时删 B2 的 `managed_provider`(259)，并回退 Phase 2d 刚在 `lifecycle`/`orchestrator`/`managed_provider` 上实施的 TD-03 硬约束与 `execution-infrastructure-design.md` §7 的裁决对象。
2. **A4 的 801 行**：`docs/decisions.md` P14 的"保留"是否仍然有效。
3. **v2 源码去留**：见 7.3。
