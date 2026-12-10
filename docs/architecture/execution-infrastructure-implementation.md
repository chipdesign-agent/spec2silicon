# Execution Infrastructure — Implementation

> 实现细节文档。描述每个模块的实现方式、接口契约和扩展指南。
> 文档时间：2026-12-09

---

## 1. 模块总览

```
app/sandbox/
├── environment.py          # 执行环境注册（Environment + ToolchainManifest + Profile）
├── instance.py             # SandboxInstance 状态机
├── lifecycle.py            # SandboxLifecycleManager
├── leases.py               # SandboxLeaseStore + Fencing 校验
├── cleanup.py              # CleanupManager
├── runtime_adapter.py      # RuntimeAdapter Protocol + DockerRuntimeAdapter
├── controller.py           # HostSandboxController（Docker CLI 操作）
├── executor.py             # ManagedDockerExecutor（Worker 消费端）
├── models.py               # ContainerSpec / ContainerRef / ContainerInspection
├── storage.py              # ExecutionStore / MetricsStore（MySQL）
└── limits.py               # 容器配额管理

app/tools/eda/
├── execution_provider.py   # ExecutionProvider Protocol + Local/Remote Provider
├── managed_provider.py     # ManagedExecutionProvider（桥接 Provider ↔ Sandbox）
├── capability.py           # Capability Registry
├── tool_registrations.py   # 13 个工具登记
├── tool_adapter.py         # ToolAdapter Protocol + Yosys/OpenROAD Adapter
├── flow_definition.py      # Flow/Stage 定义引擎
├── builtin_flows.py        # 6 条内置 Flow
├── fpga_runner.py          # FPGA 实现流 Runner
├── asic_runner.py          # ASIC 实现流 Runner
├── fpga_impl.py            # FPGA 模型（Target/Request/Report）
└── asic_impl.py            # ASIC 模型（Target/Request/Report/PPA）

app/api/v3/
└── implementation.py       # REST API（11 个端点）
```

---

## 2. ExecutionProvider

### 2.1 Protocol

```python
class ExecutionProvider(Protocol):
    provider_kind: str
    def probe_tool(self, tool_name: str) -> ToolProbeResult: ...
    def submit(self, request: ExecutionRequest) -> ExecutionHandle: ...
    def query(self, handle: ExecutionHandle) -> ExecutionStatus: ...
    def cancel(self, handle: ExecutionHandle) -> bool: ...
    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs: ...
```

### 2.2 三种实现

| Provider | 执行环境 | 隔离 | 用途 |
|---|---|---|---|
| `LocalExecutionProvider` | 宿主进程 | 无 | 开发/调试 |
| `RemoteExecutionProvider` | 远程 EDA 服务器 | 远端控制 | 商业工具 |
| `ManagedExecutionProvider` | Docker 受管容器 | 完全隔离 | 生产执行 |

### 2.3 扩展指南

新增 Provider 只需实现 Protocol 的 5 个方法。Runner 不关心底层执行方式。

---

## 3. RuntimeAdapter

### 3.1 Protocol

```python
class RuntimeAdapter(Protocol):
    runtime_type: str
    def resolve_image(self, image, *, pull) -> ResolvedImage: ...
    def create(self, spec, *, image) -> RuntimeContainerRef: ...
    def start(self, ref) -> None: ...
    def inspect(self, ref) -> RuntimeContainerState: ...
    def sample(self, ref) -> RuntimeResourceSample | None: ...
    def capture_logs(self, ref, *, sink, budget_bytes) -> object: ...
    def preview_logs(self, path, *, limit) -> RuntimeLogChunk: ...
    def stop(self, ref, *, grace_s) -> RuntimeStopReport: ...
    def remove(self, ref) -> None: ...
    def verify_resources(self, ref, spec) -> None: ...
    def list_managed(self) -> tuple[RuntimeContainerRef, ...]: ...
```

### 3.2 DockerRuntimeAdapter

包装 `HostSandboxController`，将 Docker 专有逻辑封装在适配器内部。

### 3.3 扩展指南

新增运行时（gVisor/Firecracker）只需实现 `RuntimeAdapter` Protocol。
业务层（LifecycleManager/ManagedProvider）无需修改。

---

## 4. SandboxInstance 状态机

### 4.1 状态定义

```
PENDING → PROVISIONING → READY → RUNNING → SUCCEEDED
                              ↓         ↓
                           FAILED    TIMED_OUT
                              ↓         ↓
                         TERMINATING → TERMINATED

任何活跃状态 → LOST → TERMINATING → TERMINATED
```

### 4.2 转换规则

定义在 `VALID_TRANSITIONS` 字典中。每次转换产生 `StateTransition` 记录，
包含 from/to/timestamp/reason/actor。

### 4.3 不可变性

`SandboxInstance` 是 frozen Pydantic 模型。`transition()` 返回新实例，
原实例不变。历史转换记录在 `history` 元组中。

---

## 5. SandboxLease + Fencing

### 5.1 租约生命周期

```
acquire() → ACTIVE → heartbeat() → 续期
                  → release() → RELEASED
                  → expire_stale() → EXPIRED
                  → revoke() → REVOKED
```

### 5.2 Fencing 校验

```python
decision = store.check_fencing(
    instance_id="inst-001",
    worker_id="worker-1",
    fencing_token=5,
)
if decision.accepted:
    store.mark_result_submitted(instance_id="inst-001", fencing_token=5)
```

校验条件：
1. 租约存在且 ACTIVE
2. 未过期
3. worker_id 匹配
4. fencing_token 匹配
5. 未重复提交

---

## 6. Environment Registry

### 6.1 数据模型

```python
class ExecutionEnvironment(BaseModel):
    environment_id: str
    image_reference: str       # 镜像引用
    image_digest: str          # sha256:<64 hex>
    toolchain: ToolchainManifest  # 工具链清单
    capability_bindings: tuple    # 绑定的 Capability
    resource_profile_id: str      # 资源档案
    security_profile_id: str      # 安全档案
    version: int
    status: EnvironmentStatus
```

### 6.2 查找方式

- `get(environment_id)` — 按 ID 查找最新活跃版本
- `find_by_capability("yosys")` — 查找提供指定 Capability 的环境
- `find_by_tool("openroad")` — 查找包含指定工具的环境

### 6.3 内置环境

| ID | 工具链 | 用途 |
|---|---|---|
| cda-eda-simulation | Verilator + cocotb + Make | 仿真 |
| cda-eda-formal | Yosys + SBY | 形式验证 |
| cda-eda-synthesis | Yosys | 综合 |
| cda-eda-backend | Yosys + OpenROAD + OpenSTA | 物理实现 |

---

## 7. REST API

### 7.1 端点列表

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v3/implementation/tools` | 工具目录 |
| GET | `/api/v3/implementation/tools/{name}` | 工具详情 |
| GET | `/api/v3/implementation/flows` | Flow 列表 |
| GET | `/api/v3/implementation/flows/{id}` | Flow 详情 |
| GET | `/api/v3/implementation/stages` | 阶段类型枚举 |
| GET | `/api/v3/implementation/categories` | 工具类别枚举 |
| GET | `/api/v3/implementation/targets` | 实现目标枚举 |
| GET | `/api/v3/implementation/environments` | 环境列表 |
| GET | `/api/v3/implementation/environments/{id}` | 环境详情 |
| GET | `/api/v3/implementation/resource-profiles` | 资源档案列表 |
| GET | `/api/v3/implementation/security-profiles` | 安全档案列表 |

### 7.2 前端消费

`ImplementationCanvasPage.tsx` 调用：
- `/api/v3/implementation/flows` — 获取 Flow 定义
- `/api/v3/implementation/environments` — 获取环境列表
- API 不可用时回退到内置数据

---

## 8. 测试覆盖

| 测试文件 | 测试数 | 覆盖范围 |
|---|---|---|
| test_capability_registry.py | 31 | Capability Registry |
| test_flow_definition.py | 26 | Flow Definition |
| test_impl_models.py | 26 | FPGA/ASIC 模型 |
| test_impl_runners.py | 19 | Runner 持久化 |
| test_execution_provider.py | 21 | ExecutionProvider |
| test_tool_adapter.py | 22 | ToolAdapter |
| test_implementation_api.py | 18 | REST API |
| test_environment.py | 37 | Environment |
| test_sandbox_lifecycle.py | 34 | Lifecycle |
| test_sandbox_leases.py | 33 | Lease + Fencing |
| test_cleanup_manager.py | 9 | Cleanup |
| test_runtime_adapter.py | 20 | RuntimeAdapter |
| **合计** | **296** | — |

---

## 9. 后续规划

| 项目 | 优先级 | 说明 |
|---|---|---|
| MySQL 持久化 Environment/Instance/Lease | P0 | 当前为内存存储 |
| Worker ↔ ManagedProvider 集成 | P0 | 全链路打通Job → Environment → Sandbox |
| gVisor RuntimeAdapter | P1 | 接口已预留 |
| Firecracker RuntimeAdapter | P2 | 接口已预留 |
| 前端 Environment 选择器 | P1 | 用户选择执行环境 |
| 磁盘配额 | P2 | 依赖存储驱动支持 |
