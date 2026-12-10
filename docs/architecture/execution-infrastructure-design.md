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
| MySQL 持久化 Environment/Instance/Lease | 已做 | 见 `app/persistence/execution_infra_store.py`；ORFS 运行记录另见 `orfs_run_store.py` |
| gVisor / Firecracker Runtime Adapter | 未做 | 接口已预留，实现待需求驱动 |
| 磁盘配额（inode/大小限制） | 未做 | Docker overlay2 不原生支持 per-container 配额 |
| AppArmor/SELinux profile | 未做 | 依赖部署环境，当前使用 Docker 默认 |
| User Namespace Remapping | 未做 | 依赖 Docker daemon 配置 |
| 前端 Implementation Canvas 接入 Environment API | 部分 | 已接 ORFS 提交与 PPA 展示；Environment 列表仍未接入 UI |
| `DockerRuntimeAdapter.verify_resources` | 未实现 | 当前直接返回，不产生任何校验结论；需真实核对请走 `controller.verify_observed` |
