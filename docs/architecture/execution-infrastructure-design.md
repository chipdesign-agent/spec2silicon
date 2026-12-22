# Execution Infrastructure — Design & Implementation

> 基于只读审计结果，设计并实现 Execution Environment Management 和 Sandbox Lifecycle Management。
> 文档时间：2026-12-09

---

## 1. 架构总览

### 1.1 分层架构

```
┌─────────────────────────────────────────────────────────────────┐
│              工具 Runner 层（app/tools/eda/）                    │
│  YosysRunner / CocotbRunner / CoverageRunner / SbyRunner        │
│  OpenROADRunner / OrfsRunner                                    │
│  职责：拼命令、跑工具、只读工具报告解析产物、ArtifactStore 持久化   │
│  不关心：工具在哪执行、容器怎么创建、安全怎么隔离                    │
│  阶段接线由 ImplementationFlow + ExecutionOrchestrator 组装        │
├─────────────────────────────────────────────────────────────────┤
│                    ExecutionProvider 层                          │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────────┐ │
│  │ LocalProvider  │  │ RemoteProvider │  │ ManagedProvider    │ │
│  │ ProcessExecutor│  │ McpBridge      │  │ Lifecycle Manager  │ │
│  │ 宿主进程       │  │ MCP 桥         │  │ → Docker 受管容器   │ │
│  └────────────────┘  └────────────────┘  └────────────────────┘ │
├─────────────────────────────────────────────────────────────────┤
│                    Sandbox Lifecycle 层                          │
│  ┌──────────────────┐  ┌────────────────┐  ┌────────────────┐  │
│  │ SandboxInstance  │  │ SandboxLease   │  │ CleanupManager │  │
│  │ 状态机 (10 态)   │  │ 租约+Fencing   │  │ 孤儿回收       │  │
│  └──────────────────┘  └────────────────┘  └────────────────┘  │
├─────────────────────────────────────────────────────────────────┤
│                    Runtime Adapter 层                            │
│  ┌──────────────────┐  ┌────────────────────────────────────┐  │
│  │ HostSandbox      │  │ Security / Resource Profiles       │  │
│  │ Controller       │  │ 安全策略 + 资源配额（可配置实体）    │  │
│  │ Docker CLI       │  │                                    │  │
│  └──────────────────┘  └────────────────────────────────────┘  │
├─────────────────────────────────────────────────────────────────┤
│                    Environment 层                                │
│  ┌──────────────────┐  ┌────────────────────────────────────┐  │
│  │ ExecutionEnv     │  │ Capability Registry                │  │
│  │ 镜像+工具链+版本 │  │ 工具能力声明 + 环境映射             │  │
│  └──────────────────┘  └────────────────────────────────────┘  │
├─────────────────────────────────────────────────────────────────┤
│                    持久化层                                      │
│  MySQL (元数据)  │  MinIO (Artifact)  │  SQLite (回归)          │
└─────────────────────────────────────────────────────────────────┘
```

### 1.2 数据流

```
用户提交 Run
    │
    ▼
API Server → Job Queue → Worker 领取
    │
    ▼
Worker 选择 Environment → 查找匹配 Capability 的环境
    │
    ▼
ExecutionProvider.submit(ExecutionRequest)
    │
    ├── LocalProvider → ProcessExecutor.run() → 宿主执行
    │
    ├── RemoteProvider → McpBridgeAdapter.submit() → 远程执行
    │
    └── ManagedProvider → SandboxLifecycleManager
                              │
                              ├── provision() → SandboxInstance(PENDING→PROVISIONING→READY)
                              ├── SandboxLeaseStore.acquire() → 租约 + Fencing Token
                              ├── HostSandboxController.create() → Docker 容器
                              ├── start() → SandboxInstance(READY→RUNNING)
                              ├── 等待完成 → SUCCEEDED/FAILED/TIMED_OUT
                              ├── collect() → ExecutionOutputs → ArtifactStore
                              └── terminate() → TERMINATING→TERMINATED
```

---

## 2. 核心模型

### 2.1 ExecutionEnvironment

```python
class ExecutionEnvironment(BaseModel):
    environment_id: str          # 唯一标识
    name: str                    # 可读名称
    runtime_type: str            # "docker" | "gvisor" | "firecracker" | "remote"
    image_reference: str         # 镜像引用（含 tag）
    image_digest: str            # sha256:<64 hex>（不可变）
    toolchain: ToolchainManifest # 工具链清单
    capability_bindings: tuple   # 绑定的 Capability 名称
    resource_profile_id: str     # 资源档案引用
    security_profile_id: str     # 安全档案引用
    version: int                 # 版本号
    status: EnvironmentStatus    # DRAFT → ACTIVE → DEPRECATED → ARCHIVED
```

**关键约束：**
- 镜像必须用 digest 固定版本，不允许只依赖 tag
- 一个 Environment 可包含多个 Capability
- 一个 Capability 可由不同 Environment 提供
- 已执行的 Run 保留使用的 Environment 版本

### 2.2 SandboxInstance

```python
class SandboxInstance(BaseModel):
    instance_id: str             # 唯一标识
    environment_id: str          # 使用的执行环境
    environment_version: int     # 环境版本
    run_id: str                  # 关联的 Run
    attempt_id: str              # 关联的 Attempt
    container_id: str            # Docker 容器 ID
    state: InstanceState         # 10 种状态
    fencing_token: int           # 防覆盖令牌
    resource_profile_id: str     # 资源档案
    security_profile_id: str     # 安全档案
    history: tuple[StateTransition, ...]  # 状态转换历史
```

**状态机：**
```
PENDING → PROVISIONING → READY → RUNNING → SUCCEEDED
                              ↓         ↓
                           FAILED    TIMED_OUT
                              ↓         ↓
                         TERMINATING → TERMINATED

任何活跃状态 → LOST → TERMINATING → TERMINATED
```

### 2.3 SandboxLease

```python
class SandboxLease(BaseModel):
    lease_id: str                # 唯一标识
    instance_id: str             # 绑定的实例
    worker_id: str               # 持有者
    fencing_token: int           # 防覆盖令牌
    state: SandboxLeaseState     # ACTIVE → EXPIRED/RELEASED/REVOKED
    acquired_at: datetime
    heartbeat_at: datetime
    expires_at: datetime
    result_submitted: bool       # 防止重复提交
```

**Fencing 规则：**
1. 每个 instance 的 fencing_token 单调递增
2. 结果提交必须匹配当前 fencing_token
3. 旧 Attempt 恢复后不能覆盖新 Attempt 的结果
4. 租约过期/撤销后，持有者不能再提交结果

---

## 3. 安全模型

### 3.1 SecurityProfile

| 配置项 | 默认值 | 说明 |
|---|---|---|
| read_only_rootfs | True | 根文件系统只读 |
| network_policy | "none" | 完全断网 |
| cap_drop_all | True | 删除所有 Linux capabilities |
| no_new_privileges | True | 禁止提权 |
| run_as_non_root | True | 非 root 运行 |
| device_access | False | 禁止设备访问 |
| tmpfs_noexec | True | tmpfs 禁止执行 |
| tmpfs_nosuid | True | tmpfs 禁止 suid |

### 3.2 Docker 安全参数（硬编码在 whitelist.py）

```
docker create
    --read-only                          # 根文件系统只读
    --network=none                       # 完全断网
    --cap-drop=ALL                       # 删除所有 capabilities
    --security-opt=no-new-privileges     # 禁止提权
    --tmpfs=/tmp:rw,noexec,nosuid,size=64m  # 受限临时存储
    --cpus=N                             # CPU 配额
    --memory=Nm                          # 内存限制
    --memory-swap=Nm                     # swap = memory（禁止 swap 绕过）
    --pids-limit=N                       # 进程数限制
    --user=uid:gid                       # 非 root 用户
```

### 3.3 安全边界

| 威胁 | 防护 |
|---|---|
| 恶意 RTL/测试代码 | `--read-only` + `--network=none` + `--cap-drop=ALL` |
| 内存耗尽 | `--memory` + `--memory-swap`（禁止 swap 绕过） |
| 进程 fork 炸弹 | `--pids-limit` |
| 提权攻击 | `--security-opt=no-new-privileges` + `--user` 非 root |
| 容器逃逸 | `--cap-drop=ALL` + `--read-only` + 无 Docker Socket |
| 旧 Attempt 覆盖新结果 | Fencing Token + SandboxLease 校验 |
| Worker 崩溃后孤儿容器 | CleanupManager 定时扫描 + 自动回收 |

---

## 4. 实现清单

### 4.1 新增文件

| 文件 | 行数 | 职责 |
|---|---|---|
| `app/sandbox/environment.py` | 496 | Environment + ToolchainManifest + ResourceProfile + SecurityProfile |
| `app/sandbox/instance.py` | 250 | SandboxInstance 状态机 |
| `app/sandbox/lifecycle.py` | 336 | SandboxLifecycleManager |
| `app/sandbox/leases.py` | 444 | SandboxLeaseStore + Fencing 校验 |
| `app/sandbox/cleanup.py` | 199 | CleanupManager |
| `app/tools/eda/managed_provider.py` | 248 | ManagedExecutionProvider |

### 4.2 修改文件

| 文件 | 变化 |
|---|---|
| `app/sandbox/models.py` | +memory_swap_mib, +seccomp_profile |
| `app/sandbox/controller.py` | +memory-swap flag, +seccomp flag |
| `app/runtime/whitelist.py` | +memory-swap pattern, +seccomp pattern |

### 4.3 新增测试

| 文件 | 测试数 |
|---|---|
| `test_environment.py` | 37 |
| `test_sandbox_lifecycle.py` | 34 |
| `test_sandbox_leases.py` | 33 |
| `test_cleanup_manager.py` | 9 |
| **合计** | **113** |

### 4.4 测试基线

| 层 | 结果 |
|---|---|
| 后端 pytest | **2976 passed**, 1 skipped |
| 前端 vitest | **764 passed** |

> 上表是当时那一阶段的快照。ORFS 接线完成后（见 4.5）的最新计数写在 `PROGRESS.md`，
> 本文件不再重复维护具体数字，避免两处基线不一致。

### 4.5 ORFS 开源后端链路（2026-12-09 接线）

Runner 层新增/接线的部分，全部走“只读工具报告”的口径（红线 8/9）：

| 文件 | 行数 | 职责 |
|---|---|---|
| `app/tools/eda/orfs.py` | 578 | `OrfsRunner`：6 阶段 make 调用 + `OrfsReport` / `OrfsPPA` 解析（`signoff` 恒为 False） |
| `app/tools/eda/orfs_manager.py` | 340 | `OrfsRunManager`：有界后台执行、CAS 状态机、stale reap |
| `app/persistence/orfs_run_schema.py` | 63 | `platform_orfs_runs` 声明式 TableLayout（migration `unified_18_orfs_runs`） |
| `app/persistence/orfs_run_store.py` | 276 | 提交/领取/回写：全部读写带 `scope_key`，读回复核 report_json |
| `app/api/v3/implementation.py` | — | `POST/GET /api/v3/implementation/orfs-runs`（202 语义，未配置 context 时 503） |
| `app/tools/eda/builtin_flows.py` | — | 注册 `ASIC_ORFS_FLOW`（flow_id=`asic-orfs`，6 阶段 + 端口边） |
| `web/src/api/orfs.ts` | 275 | 前端契约解析：非有限数直接报错，缺键显示 `—`，绝不补 0 |
| `web/src/components/orfs/OrfsRunPanel.tsx` | 344 | Canvas 触发入口 + PPA 表 + 口径声明（单 corner / 仅详细布线器 DRC） |

口径约束（前端必须原样展示，不得省略）：`timing_scope=single_corner_orfs_finish`、
`drc_scope=detailed_router_only`、`signoff=false`、`simulation_pass=false`——ORFS 的结论
不替代真实仿真 PASS。

---

## 5. 验收标准达成情况

| 验收项 | 状态 | 证据 |
|---|---|---|
| Agent 不需要知道底层 Sandbox Runtime | ✅ | ManagedProvider 封装所有 Docker 细节 |
| 提交 Execution Contract 即可 | ✅ | ExecutionRequest 不含 Docker 参数 |
| 执行基础设施负责环境选择 | ✅ | Environment Registry + capability_bindings |
| 资源分配 | ✅ | ResourceProfile（可配置实体） |
| 安全隔离 | ✅ | SecurityProfile + Docker 硬编码参数 |
| 实例生命周期 | ✅ | SandboxInstance 10 态状态机 |
| 结果提交 | ✅ | SandboxLease + Fencing Token 校验 |
| 资源回收 | ✅ | CleanupManager 定时扫描 |

---

## 6. 未实现 / 后续规划

| 项目 | 状态 | 说明 |
|---|---|---|
| MySQL 持久化 Environment | 读侧已接线 | `EnvironmentStore` + `resolve_environments()` / `resolve_environment()`（`app/persistence/execution_infra_store.py`），由 `/api/v3/implementation/environments*` 消费；表 `platform_execution_environments` 早已在统一迁移集里，本轮零 DDL |
| MySQL 持久化 Instance / Lease | **NOT WIRED** | 代码与表均在，但依赖一等 `SandboxInstance` 实体，与 Workspace Phase 2 结论（暂不引入）冲突，故保留不接；并发额度由 `scheduling.ResourceLeaseStore` 承担 |
| Environment 注册表兜底 | 已修 | 接线前生产路径**从没有人调用** `register_builtin_environments()`（只有测试调），两个只读端点恒返空；现无上下文时直接给 `create_builtin_environments()` 并标 `source=builtin_no_db`，存储故障返 503 而不是降级成内置清单 |
| 执行侧环境硬约束（TD-03） | 已实施 | `require_executable_environment()`（`app/sandbox/environment.py`）：占位（全零 digest）或非 ACTIVE 环境在 `lifecycle.provision()` / `orchestrator._select_environment()` / `managed_provider.probe_tool()` 三条路径一律 fail-closed；`register_builtin_environments()` 文档明确禁止生产启动期调用 |
| RuntimeAdapter 模型合并（2b-2） | 已实施 | `RuntimeContainerRef = ContainerRef`、`RuntimeMountSpec = MountSpec`（以现役 `app.sandbox.models` 为权威）；`DockerRuntimeAdapter` 不再做两套模型互转 |
| `HostSandboxController` 收敛为唯一 Docker 实现（2b-2 后半） | **不做** | 裁决见 §7.4：会改变现役执行语义，且当前没有任何生产业务层消费 `RuntimeAdapter`（K1/K3 不可达），收益为零、风险不零 |
| K1/K3 接线到 MySQL 环境库 | **不做** | 会同时激活一等 `SandboxInstance` 实体，与 Workspace Phase 2 结论 3 冲突 |
| gVisor / Firecracker Runtime Adapter | 未做 | 接口已预留，实现待需求驱动 |
| 磁盘配额（inode/大小限制） | 未做 | Docker overlay2 不原生支持 per-container 配额 |
| AppArmor/SELinux profile | 未做 | 依赖部署环境，当前使用 Docker 默认 |
| User Namespace Remapping | 未做 | 依赖 Docker daemon 配置 |
| 前端 Implementation Canvas 接入 Environment API | 已接列表与来源，故障可见 | `ImplementationCanvasPage.tsx` 展示 `source`（库事实 / 内置示例），内置示例附占位说明；只读失败（含 503）改为 `role="alert"` 可见降级提示，不再静默吞掉 |
| `DockerRuntimeAdapter.verify_resources` | 未实现 | 当前直接返回，不产生任何校验结论；需真实核对请走 `controller.verify_observed` |

---

## 7. 裁决：2b-2 范围与 TD-03 终态（2026-12-12）

### 7.1 TD-03 定性：接线前置条件，不是现役缺陷

三处 `get_environment_registry()` 调用点（`app/sandbox/lifecycle.py`、`app/sandbox/orchestrator.py`、
`app/tools/eda/managed_provider.py`）都在生产不可达簇（K1/K3）。现役执行路径是
`HostSandboxController` + `ManagedDockerExecutor` + 统一执行的镜像 ID，不读该注册表。
因此“执行侧拿不到环境候选”只有在这些簇被接线时才会发生。

### 7.2 否决“启动期注册内置环境”

| 事实 | 后果 |
|---|---|
| 内置 4 条环境的 `image_digest` 是全零占位 | `lifecycle.provision()` 用 `env.pinned_reference` 调 `resolve_image(pull=False)` 必然失败 |
| `managed_provider.probe_tool()` 基于环境声明返回 `status="OK"`，不做任何真实探测 | 注册占位环境等于让“工具可用”变成伪造结论，违反红线 2 |

实测（修改前）：`find_by_tool()` 按注册顺序返回，**占位环境会排在真实环境之前**，
`probe_tool` 会选中占位环境并返回 OK。本轮改为只在可执行（非占位）环境里选。

### 7.3 终态契约（K1/K3 真正接线时必须满足）

1. 环境事实源是 MySQL `exec_infra_01_environments`（`EnvironmentStore`），登记行必须带真实 digest。
2. 执行/探测路径拿到 `source != mysql` 或占位 digest 必须 fail-closed——已由
   `require_executable_environment()` 强制，不依赖调用方自觉。
3. `probe_tool` 不得凭声明冒充实测：当前保留声明式语义，但 `reason` 明确标注“未在容器内实测”。

### 7.4 2b-2 范围

| 项 | 裁决 | 理由 |
|---|---|---|
| 合并 `MountSpec`/`RuntimeMountSpec`、`ContainerRef`/`RuntimeContainerRef` | **做** | 字段完全相同的两套模型，以现役 `app.sandbox.models` 为权威；K2（k8s）与既有测试靠别名继续工作 |
| 占位环境不得进入执行/探测（TD-03 的可执行部分） | **做** | 消除“接线即伪造”的风险，且不激活死码 |
| `HostSandboxController` 收敛为 `DockerRuntimeAdapter` 的唯一实现、生产执行路径改走 `RuntimeAdapter` | **不做** | 会改变现役执行语义（镜像、fencing、日志预算），且当前没有任何生产业务层消费 `RuntimeAdapter`，收益为零、风险不零；随 K1/K3 真正接线时一并做 |
| K1/K3 接到 MySQL 环境库 | **不做** | 会同时激活一等 `SandboxInstance` 实体，与 Workspace Phase 2 结论 3 冲突 |
