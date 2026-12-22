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
