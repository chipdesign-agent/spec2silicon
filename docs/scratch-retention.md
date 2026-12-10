# scratch 工作区与保留策略

## 适用范围与授权边界

本轮仅实现，不运行测试、验证、探测或清理。E1.7 契约冻结；已有样本、隐藏测试、受保护文件和 mutants 不修改。运行器的构建、XML、操作轨迹、波形、覆盖率及后续形式任务使用 `scratch/<run_id>/`，不再复用 `examples/*/sim_build`。`out/`、Artifact Store、录制与既有证据不迁移、不删除。

## 运行布局

- `app/runtime/workspace.py` 统一分配 UTC 时间 + UUID4 的运行 ID，`mkdir(exist_ok=False)` 防碰撞。外部业务 run_id 只作为元数据，不能成为目录路径。
- `workspace.json` 登记所有者与类型，运行全程持有 `.locks/<run_id>` 非阻塞文件租约；结束写 `finished.json`。异常、未结束目录保留，不自动终止进程或回收磁盘。
- 每次仿真有独立 cwd，固定配方 `app/tools/eda/simulation.mk`，不调用样例 Makefile 的清理目标。样例 Makefile 只读取默认模块与顶层声明。
- 构建键包含 trace 格式、coverage 开关、实际隔离模式、实际工具版本输出（Verilator/cocotb/make/C++）、源文件及测试内容、配方、镜像名称；版本不可获取时拒绝构建。键放在运行目录内，不启用跨运行可写缓存共享。相同键也不会共写编译目录。
- Docker 运行时派生只读仓库根 + 当前工作区可写挂载，移除旧示例目录写权限；不扩展宿主挂载根。未知包装器拒绝降级。
- `make fifo`/`fifo-verify` 与 verify 的 FIFO 阶段接入运行器。直接执行旧 `examples/*/Makefile` 及受保护测试内的直接 make 不属于新入口，不声称它们已迁移；本轮不执行这些入口。
- 冻结 `debug_policy.py` 的补丁输出和冻结 prompt 装配保持原样。工作区隔离不改契约、修复阈值或录制指纹规则；旧 benchmark 暂存布局和这些冻结写入点不在本轮悄悄替换。

## 磁盘准入

批次开始及每个样本/仿真开始检查实际目标文件系统的 `shutil.disk_usage`。默认保留 5 GiB，每个计划任务估算 256 MiB，通过 `CDA_MIN_FREE_BYTES`/`CDA_JOB_ESTIMATE_BYTES` 显式配置。估算不是实际配额或空间预留；运行中的磁盘竞争仍可能失败。余量不足只拒绝启动，不删文件、不 prune、不重试扩容。

## 清理入口

`make clean-scratch` 固定 dry-run，不含删除副作用。持久化工具为 `scratch/tools/clean_scratch.py`：默认 dry-run；未来人工授权实际清理时须同时给 `--apply` 和逐项 `--run-id`。没有全量 apply。

候选白名单要求：scratch 直接子目录、严格运行 ID、受管标记匹配、允许的工作区类型、已结束、默认至少保留 7 天、无 `KEEP`、无符号链接或越界解析路径。执行前持同一租约复核当前目录；批量操作只枚举一次候选，再逐项复核，避免每删除一项就重扫全部 scratch。`scratch/tools/`、锁目录、未登记目录、未结束目录、样本/隐藏测试、录制、Artifact 与 `out/` 不入白名单。不要把清理器暴露给 LLM 或非信任代码；相同 OS 账户的恶意并发改路径不属于文件租约安全保证。

无周期性清理、无启动时清理、无退出时清理。先把需要长期保存的结果归档为 Artifact，再由人决定清理运行目录。保留 `KEEP` 可无限期排除。

## 路径去个人化与保留清单

生产 Python 模块通过模块位置、`Path.home()` 与环境变量解析根目录；新模块不写宿主盘符或用户名。Dockerfile 的容器 HOME 由 `EDA_HOME` 构建参数决定，默认 `/home/cda`；既有镜像不重建、不清理。

下列受保护文件仍有个人路径，只列出，不改：

- `tests/integration/test_docker_isolation.py`
- `tests/integration/docker_checks/mounts.sh`
- `tests/integration/docker_checks/secrets.sh`
- `tests/integration/docker_checks/write.sh`

历史工具报告、coverage fixture 的来源路径以及历史说明不改写，否则会破坏来源记录。早期 `scripts/bootstrap_eda.sh`、`probe_env_wsl.sh`、`setup_wsl_env.sh` 的注释中仍保留旧调用示例，不是运行路径配置。

## 变更记录

2026-11-19：为消除运行产物互相覆盖与 trace 缓存复用，实现工作区与构建身份隔离；只调整运行设施，不调整 E1.7 修复契约。新目录布局和构建行为与历史运行不同，历史性能与新布局不能直接混比。所有后续执行由用户另行授权。

2026-11-30：按用户明确批准的 `2026-11-20-simulation` 批次清理 620 个受管工作区，共 523,755,796 bytes；逐项租约复核后删除，153 个未批准候选保留。执行结果见 `scratch/cleanup-apply-result.json`，未执行全量清理。

2026-12-06：复测得 1,660 个到期候选，交叉核对 `runs/`、`artifacts/`、`out/` 后确认其中 **40 个仍被台账与日志正文指名**（36 个回归批次目录 + 4 个仿真 run，合计仅 5,016,058 bytes），已固化为 `scratch/plan_keepset.ids` 并从建议批准集合摘出 → 建议批准 1,620 个 / 594.56 MiB；计数与口径见 `scratch/cleanup-plan-20261206.md`，实际清理仍须逐项 `--run-id`。同日按用户批准的存储备份步骤执行了冷备份（`scratch/storage-cold-20261206T085346Z/`，SHA-256 自检通过）与工作区盘稀疏化；另一次单独批准删除了 4 个 `Exited (255)` 遗留容器与 2 个孤儿匿名卷（`docker system df` volumes 2.285 GB→1.184 GB，命令精确到名字、无通配符、无全局 prune；`cda-diag-mysql` 与旧 compose 具名卷按用户决定保留），**`scratch/` 运行目录一个未删**。同时实测确认：Docker Desktop 的 `docker_data.vhdx` 不属于任何 WSL 发行版磁盘且非稀疏，`wsl --manage`、`--compact`、guest 内 `fstrim` 都无法把已分配块交还宿主，因此**不能指望磁盘回收来缓解压力**，减少 `scratch/` 实体文件才是唯一可用的手段；运行产物仍只能靠“先归档为 Artifact、再由人决定清理”这一条。本轮容器与卷的删除实测印证了这一点：回收 1.101 GB 只让 guest 内 `df` used 下降 1.0 GiB，宿主 `docker_data.vhdx` 分配量逐 MiB 未变，C 盘空闲毫无改善。另发现 `runs/regression.db` 的 672 个 ArtifactRef 已无法解析到磁盘文件，与上述归档前提不符，需在恢复对该台账的信任前单独核查。
