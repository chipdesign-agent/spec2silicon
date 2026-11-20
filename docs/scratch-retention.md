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

候选白名单要求：scratch 直接子目录、严格运行 ID、受管标记匹配、允许的工作区类型、已结束、默认至少保留 7 天、无 `KEEP`、无符号链接或越界解析路径。执行前持同一租约重新检查。`scratch/tools/`、锁目录、未登记目录、未结束目录、样本/隐藏测试、录制、Artifact 与 `out/` 不入白名单。不要把清理器暴露给 LLM 或非信任代码；相同 OS 账户的恶意并发改路径不属于文件租约安全保证。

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
