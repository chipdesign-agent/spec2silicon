# 架构债务与遗留事项登记

本清单只登记**已确认但当前阶段不处理**的事项。每条必须写明：当前状态、影响范围、是否阻塞当前阶段。
新增条目一律追加，不覆盖历史条目；结论变更时在原条目下追加"更新"行，不删改原结论。

---

## TD-01 Multi-Suite Evidence Aggregation（多 suite 证据聚合）

- **当前状态**：未处理。Stage B 明确不扩大范围，只保证主 suite 的证据进入调试输入。
- **事实**：`app/workflow/v2/context.py` 的 `build_debug_context()` 只消费 `evidence`（即 `evidences[0]`）；
  `additional_suites` 里的 `cycle_trace` / `failure_window` 已归档为 Artifact，但**不进入统一调试输入**。
- **影响范围**：一次运行包含多个 suite 时，附加 suite 的 CycleTrace 可以从 Artifact 取回，却不会出现在模型调试输入里；
  APB / AXI-Lite 增强链上实测出现过"工作区里存在 `failure_context.json`、但主证据 `failure_window` 为空"的组合，
  该现场只留在 Artifact 里。
- **是否阻塞 Stage B**：否。Stage B 的强制验收项是"Debug Context 能拿到 CycleTrace"，主 suite 已实测通过
  （FIFO 32 条、APB 9 条、AXI-Lite 32 条记录进入上下文）。
- **后续方向（仅记录）**：按 suite 维度把附加证据聚合进上下文，并保持"一份缺失不得被说成另一份缺失"的口径。

## TD-02 历史 `regression.db` 记录不含 `evidence_status`

- **当前状态**：保持不迁移（Stage B 明确要求历史数据不迁移）。
- **事实**：`app/regression/service.py` 只对**新**回归批次产出 `evidence_status` REPORT（四态：absent / invalid /
  archived / provided）；`runs/regression.db` 里的历史记录没有该 Artifact。
- **影响范围**：历史回归批次无法回答"当时两份证据各自处于哪一态"；只影响历史审计，不影响新批次判定，
  也不影响任何已归档 Artifact 的可取回性。
- **是否阻塞 Stage B**：否。
- **后续方向（仅记录）**：若将来需要历史口径，只做**只读补算**（按已归档 Artifact 重新判读），不做写迁移。

## TD-03 CycleTrace 与 FailureWindow 使用独立计数器（设计约束，非 Bug）

- **当前状态**：已确认为设计约束，**不需要修**。
- **事实**：`FailureRecorder` 的 cycle 由 `sample()` 自增，`CycleBench` 的 cycle 由 `step()` 自增，两者坐标系不同。
  实测同一次仿真里窗口 `failure_cycle=0`、轨迹 `failure_cycle=8`。因此 v2 上下文用 `failure_cycle` 与
  `cycle_failure_cycle` 两个字段分别承载，**禁止合并**；渲染文本显式标注"测试侧序号，未映射到波形时间"。
- **影响范围**：任何把两者当成同一条时间轴的读法都是错的；波形时间轴与失败 cycle 的对应关系至今未经验证，
  因此不得声称实现波形精确定位。
- **是否阻塞 Stage B**：否。

## TD-04 pytest 证据根目录并发隔离（已实施，待独立验证）

- **当前状态**：已实施 PID 隔离；**缺少独立的并发验证**。
- **事实**：`tests/integration/test_failure_evidence_split.py` 的证据根为
  `scratch/pytest-evidence/<name>-<pid>`。起因是实测一次并发运行把另一进程的 `results.xml` 抹掉，
  表现为"取证中途文件消失"（`ArtifactNotFoundError`）。
- **影响范围**：仅影响本测试文件在并发 pytest 下的稳定性，不影响产品代码。
- **是否阻塞 Stage B**：否（本轮单进程实跑 12 条全部通过，366.85s）。
- **后续方向（仅记录）**：补一条"两个进程同时跑本文件"的独立验证（各自 PID 根、互不丢文件、结论一致），
  并把该约定提升为测试目录的公共约定，而不是单个文件的注释。

---

## ENV-01 Windows Git 2.55 与 WSL Git 2.43 的 multi-pack-index 不兼容

- **当前状态**：环境兼容问题。本轮**不升级 Git、不删除缓存、不执行对象库维护**。
- **事实**：Windows 侧 `git 2.55.0.windows.5` 写出 multi-pack-index v2，WSL 侧 `git 2.43.0` 读不懂，报
  `Segmentation fault (core dumped)` / `fatal: bad pack-int-id` / `fatal: offset beyond end of packfile`。
  Windows 侧 `git fsck --no-progress --strict` exit=0（只有 dangling 对象），**对象库本身无损**。
- **当前处置**：所有 Git 操作统一走 **Windows Git**，且不与 WSL Git 并发；未改 git config、未删任何缓存文件。
- **影响范围**：WSL 内的 git 命令不可用；`app/` 与 `tests/` 不 shell out 到 git（实测 0 命中），
  因此 Python 测试链路不受影响。
- **是否阻塞 Stage B**：否。
