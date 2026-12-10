# Execution Infrastructure — Security

> 安全设计文档。描述执行基础设施的安全模型、威胁分析和防护措施。
> 文档时间：2026-12-09

---

## 1. 安全原则

1. **纵深防御**：不依赖单一安全机制，多层防护
2. **最小权限**：容器只获得完成任务所需的最小权限
3. **默认拒绝**：未显式允许的操作一律拒绝
4. **不可信输入**：所有用户提交的数据（RTL、测试、补丁）视为不可信
5. **证据优先**：安全结论只来自工具真实输出，不伪造

---

## 2. 威胁模型

### 2.1 威胁来源

| 威胁 | 来源 | 风险等级 |
|---|---|---|
| 恶意 RTL 代码 | 用户提交 | 高 |
| 恶意 cocotb 测试 | 用户提交 | 高 |
| 恶意 LLM 生成的补丁 | Agent 生成 | 中 |
| 容器逃逸 | 攻击者利用内核漏洞 | 低（但后果严重） |
| 资源耗尽（DoS） | 恶意/bug 代码 | 中 |
| 凭据泄露 | 配置错误 | 高 |
| 旧执行覆盖新结果 | Worker 崩溃/网络分区 | 中 |
| 跨租户数据访问 | 多租户隔离失败 | 高 |

### 2.2 攻击面

```
┌──────────────────────────────────────────────────┐
│ 攻击面 1：用户提交不可信代码                       │
│   RTL / Testbench / Patch → 在沙箱内执行          │
│   防护：容器隔离 + 资源限制 + 网络禁用             │
├──────────────────────────────────────────────────┤
│ 攻击面 2：API 输入验证                             │
│   用户通过 API 提交参数                           │
│   防护：Pydantic 模型校验 + 白名单命令             │
├──────────────────────────────────────────────────┤
│ 攻击面 3：Docker Socket                          │
│   如果容器能访问 docker.sock，等于 root 权限       │
│   防护：容器内无 docker.sock，--network=none       │
├──────────────────────────────────────────────────┤
│ 攻击面 4：控制面凭据                               │
│   MySQL/MinIO/API Key 等敏感信息                  │
│   防护：容器内不注入控制面凭据，Secret 加密存储     │
├──────────────────────────────────────────────────┤
│ 攻击面 5：Fencing / 结果覆盖                      │
│   旧 Attempt 恢复后覆盖新结果                     │
│   防护：Fencing Token + SandboxLease 校验         │
└──────────────────────────────────────────────────┘
```

---

## 3. 容器安全

### 3.1 Docker 安全参数

所有受管容器创建时强制以下参数（硬编码在 `whitelist.py`）：

| 参数 | 值 | 防护目的 |
|---|---|---|
| `--read-only` | 根文件系统只读 | 防止修改容器内文件 |
| `--network=none` | 完全禁用网络 | 防止网络攻击和数据外泄 |
| `--cap-drop=ALL` | 删除所有 Linux capabilities | 最小权限原则 |
| `--security-opt=no-new-privileges` | 禁止提权 | 防止 setuid/ capabilities 提权 |
| `--tmpfs=/tmp:rw,noexec,nosuid,size=64m` | 受限临时存储 | 可写空间但禁止执行和 suid |
| `--memory=Nm` | 内存硬限制 | 防止内存耗尽 |
| `--memory-swap=Nm` | swap = memory | **禁止 swap 绕过内存限制** |
| `--cpus=N` | CPU 配额 | 防止 CPU 耗尽 |
| `--pids-limit=N` | 进程数限制 | 防止 fork 炸弹 |
| `--user=uid:gid` | 非 root 用户 | 降低容器内权限 |

### 3.2 安全档案（SecurityProfile）

两个内置安全档案：

**sandbox-strict（默认）：**
- 根文件系统只读
- 网络完全禁用
- 所有 capabilities 删除
- 禁止提权
- 非 root 运行
- 禁止设备访问

**sandbox-with-network：**
- 与 strict 相同，但允许受限网络访问
- 仅用于需要连接远程 EDA Provider 的任务

### 3.3 挂载安全

- 源码挂载默认只读（`readonly`）
- 只有 `sim_build/` 和 `out/` 可写
- 挂载路径由控制面决定，用户不能指定任意 host path
- 挂载白名单在 `CONTAINER_FLAG_PATTERNS` 中强制校验

### 3.4 镜像安全

- 镜像必须用 digest 固定版本（`sha256:<64 hex>`）
- 不允许只依赖 tag（tag 可被覆盖）
- `HostSandboxController.resolve_image()` 校验 digest 与批准值一致
- 镜像拉取只允许网络故障时一次有界重试

---

## 4. Fencing 与防覆盖

### 4.1 威胁场景

```
时间线：
T1: Worker A 领取 Job，Attempt 1，fencing_token=100
T2: Worker A 创建容器，开始执行
T3: Worker A 崩溃（OOM / Kill / 网络分区）
T4: 租约过期，Job 重新排队
T5: Worker B 领取 Job，Attempt 2，fencing_token=101
T6: Worker B 创建新容器，开始执行
T7: Worker A 恢复！旧容器仍在运行
T8: Worker A 的旧容器尝试提交结果
```

### 4.2 防护机制

**三层防护：**

1. **Fencing Token（Job 级）**
   - 每次 Attempt 分配单调递增的 fencing_token
   - `ExecutionStore.finish()` 校验 fencing_token 匹配
   - 旧 token 的写回被拒绝（`ConflictError`）

2. **SandboxLease（Instance 级）**
   - 每个 SandboxInstance 绑定一个租约
   - 租约包含 worker_id + fencing_token
   - 结果提交前必须通过 `check_fencing()` 校验
   - 校验内容：租约状态 + worker 身份 + fencing token + 未重复提交

3. **容器名绑定**
   - 容器名格式：`cda-<job12>-a<attempt>-f<fencing>`
   - 容器标签包含 fencing_token
   - `verify_observed()` 核对容器实际配置与 spec 一致

### 4.3 校验流程

```
结果提交 → SandboxLeaseStore.check_fencing()
    │
    ├── 租约不存在？ → 拒绝
    ├── 租约已过期？ → 拒绝
    ├── worker 不匹配？ → 拒绝
    ├── fencing_token 不匹配？ → 拒绝
    ├── 结果已提交？ → 拒绝（防重复写入）
    └── 全部通过 → 接受 → mark_result_submitted()
```

---

## 5. 控制面隔离

### 5.1 凭据隔离

| 凭据 | 存储位置 | 容器内可见？ |
|---|---|---|
| MySQL 密码 | 控制面环境变量 / SecretBox | ❌ |
| MinIO 凭据 | 控制面环境变量 / SecretBox | ❌ |
| API Key / LLM Secret | SecretBox 加密存储 | ❌ |
| OIDC Client Secret | SecretBox 加密存储 | ❌ |
| Docker Socket | 宿主 /var/run/docker.sock | ❌ 不挂载 |

### 5.2 网络隔离

- 容器 `--network=none`：完全断网
- 容器无法访问 MySQL (3306)、MinIO (9000)、API (8000)
- 远程 EDA Provider 走控制面 MCP Bridge，容器不直接连接

### 5.3 文件系统隔离

- 容器根文件系统只读
- 源码挂载只读
- 只有 `sim_build/` 和 `out/` 可写（tmpfs 或 bind mount）
- 容器无法修改宿主文件

---

## 6. 资源限制

### 6.1 资源档案

| 档案 | CPU | 内存 | PID | 超时 | 用途 |
|---|---|---|---|---|---|
| small | 1 | 2 GiB | 256 | 600s | 仿真、覆盖率 |
| medium | 2 | 4 GiB | 512 | 1800s | 综合、形式验证 |
| large | 4 | 8 GiB | 1024 | 3600s | 物理实现 |

### 6.2 硬上限

| 资源 | 硬上限 | 来源 |
|---|---|---|
| CPU | 8 | `HARD_MAX_CPUS` |
| 内存 | 16 GiB | `HARD_MAX_MEMORY_MIB` |
| 超时 | 3600s | `HARD_MAX_TIMEOUT_S` |
| PID | 65536 | `ContainerSpec.pids_limit` |
| 容器数 | 32 | `HARD_MAX_CONTAINERS` |
| 日志 | 64 MiB | `DEFAULT_LOG_BUDGET_BYTES` |

### 6.3 配额管理

- 默认最多 3 个受管容器同时运行（`DEFAULT_MAX_CONTAINERS`）
- 创建前检查配额：先回收已退出容器，仍超限则拒绝
- 跨进程靠 `cda.managed=1` 标签计数兜底

---

## 7. 清理与回收

### 7.1 CleanupManager

- 定时扫描（默认 60s 间隔）
- 过期租约自动标记 EXPIRED
- 孤儿实例（无租约 + 活跃状态）自动终止
- LOST 实例超过保留时间（默认 5 分钟）自动清理
- 所有操作幂等

### 7.2 容器回收

- `HostSandboxController._ensure_capacity()`：创建前回收已退出容器
- 回收宽限期 60s（`DEFAULT_REAP_GRACE_S`），避免与日志采集冲突
- 只回收 `cda.managed=1` 标签的容器，不碰未知容器
- 不使用 `docker system prune`（避免误删）

### 7.3 Worker 崩溃恢复

1. Worker 心跳停止 → 60s 后租约过期 → Worker 标记 LOST
2. Job 重新排队 → 新 Worker 领取 → 新 Attempt + 新 fencing_token
3. CleanupManager 发现旧容器（孤儿）→ 终止 + 删除
4. 旧 Worker 恢复后尝试提交 → Fencing Token 校验拒绝

---

## 8. 安全审计清单

| 检查项 | 状态 | 验证方式 |
|---|---|---|
| 容器无法访问网络 | ✅ | `--network=none` 硬编码 |
| 容器无法访问 Docker Socket | ✅ | 不挂载 `/var/run/docker.sock` |
| 容器无法修改只读源码 | ✅ | `--read-only` + mount `readonly` |
| 容器无法获取控制面凭据 | ✅ | 不注入环境变量 |
| 容器无法访问未授权 Host Mount | ✅ | 白名单 `CONTAINER_FLAG_PATTERNS` |
| 超出资源限制的任务被限制 | ✅ | `--memory` + `--cpus` + `--pids-limit` |
| 用户无法通过 API 修改安全策略 | ✅ | SecurityProfile 服务端控制 |
| 旧 Attempt 不能覆盖新结果 | ✅ | Fencing Token + SandboxLease |
| 镜像版本不可漂移 | ✅ | digest 固定 |
| 命令白名单不可绕过 | ✅ | `ProcessExecutor` + `CommandRegistry` |
| `shell=True` 禁止 | ✅ | 所有进程用参数数组 |
| 日志无凭据泄露 | ✅ | `redact_text()` 脱敏 |

---

## 9. 已知限制与后续规划

| 项目 | 当前状态 | 后续规划 |
|---|---|---|
| seccomp 自定义 profile | 使用 Docker 默认 | 可配置自定义 profile |
| AppArmor/SELinux | 使用系统默认 | 可配置自定义 profile |
| 磁盘配额（inode/大小） | 无（Docker overlay2 不支持 per-container） | 依赖存储驱动支持 |
| User Namespace Remapping | 依赖 Docker daemon 配置 | 可配置 per-container |
| 设备访问控制 | 默认禁止所有 | 可配置白名单设备 |
| 网络策略（restricted） | 未实现 | 需要 eBPF 或代理 |
