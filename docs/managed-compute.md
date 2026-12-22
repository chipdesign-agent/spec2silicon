# ChipDesign 远端计算与工具接入

## 选择接入方式

- 已有统一队列、MySQL 和 MinIO 的受信 Linux 节点使用 `cda-compute`。Worker 在目标机领取一个符合条件的作业，按原有运行时、版本和原生报告解析器发布。Lint、仿真、综合等仍需镜像和运行配置实际支持。
- 只开放服务端点的仿真节点使用 `cda-eda-runner`。它支持 HTTP Provider 的七项操作，只有登记的 Verilator/Cocotb 可见套件能运行，无需数据库凭据。已有厂商 HTTP/MCP 适配器沿用原接口。Verify 只接受经过探测批准、固定版本并匹配 Cocotb 和 results-xml 的仿真工具。工具可登记的能力范围可能更大。
- 图形桌面可配置 ETX、NoMachine 或 VNC 网关的 HTTPS 入口。桌面登录、账号生命周期和目录服务由站点负责。ChipDesign 不接收用户 SSH 密码或厂商控制台命令。

## 安装与计算环境

在每台参与执行的 Linux 机器上使用同版本的完整检出和项目锁定环境。在虚拟环境内执行 `python -m pip install --no-deps -e .` 安装命令。SSH 非交互会话和调度节点的 PATH 都必须能解析 cda-compute。按 README 部署 Worker 需要的数据库、对象存储、已登记宿主配额、镜像和执行配置。只在受信执行节点配置这些凭据。远端并不接收本机的 .env。远程节点使用已有统一 Worker 的隔离存储检查，不支持直接接入任意生产库。

管理员将下列 JSON 保存到受控文件，并在 API、派发机、登录节点和执行节点设置相同内容的 `CDA_COMPUTE_FILE` 绝对路径。CLI 默认也可读 ~/.config/chipdesign/compute.json。示例故意使用不可执行的零摘要，启用前实测工具版本，替换为节点已安装的 Docker 镜像 ID 并改为 active。Kubernetes direct 使用仓库镜像摘要。环境 ID 在同一清单中唯一。

```json
[{
  "scope": "local/default/dev",
  "host_id": "eda-pool",
  "scheduler": "slurm",
  "queue": "eda",
  "ssh_alias": "eda-login",
  "cpus": 2, "memory_mib": 3072, "wall_minutes": 90, "wait_s": 120,
  "stages": ["lint", "simulation"],
  "environment": {
    "environment_id": "linux-eda", "version": 1, "name": "Linux EDA",
    "runtime_type": "docker", "status": "draft",
    "image_reference": "example/eda",
    "image_digest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
    "toolchain": {"tools": [{"name": "verilator", "version": "unverified"}]}
  }
}]
```

- `cda-compute inspect linux-eda` 查看脱敏投影。配置检查通过不代表已连接。Settings → Remote EDA Providers → Environments 分别显示声明、工作区有效会话和已占用租约。会话按过期时间统计，可能包含刚退出的 Worker。
- `cda-compute dispatch linux-eda` 由管理员或外部调度服务触发一次。SSH 使用本机别名、已登记的主机密钥和非交互认证。只发送固定调用、环境 ID 和配置指纹。远端重新读取本站策略，配置不一致即停止。指纹用于一致性核对，身份来自 SSH 和操作系统权限。
- `direct` 不填 queue，可移除 ssh_alias 在本机运行。批处理支持 [Slurm srun](https://slurm.schedmd.com/srun.html)、[LSF bsub -K](https://www.ibm.com/docs/en/spectrum-lsf/10.1.0?topic=options-k)、[SGE 同步 qsub](https://dyn.manpages.debian.org/testing/gridengine-client/sge_submit.1.en.html) 和 PBS Pro 风格的 qsub。部署前确认本站队列、内存单位、SGE smp 并行环境、作业可见 PATH 和 Docker 配额。Slurm 可用 `license_feature` 请求一个站点资源。实际厂商授权仍由工具判定。
- 可选 `uid`、`gid` 和 `mount_root` 在执行节点检查有效用户、主组和可访问的挂载点。不会创建 NFS/Lustre 挂载或把共享目录自动映射到沙箱。可选 `desktop` 和 `desktop_url` 必须成对设置，仅允许无凭据、无查询参数的 HTTPS 门户。
- 领取前按工作区、阶段和时限过滤并预留 120 秒。其他现有 Worker 仍可领取同一队列。该命令不将指定 Run 强制改派，不会自行生成任务。基础、冻结和高级执行仍各自受部署镜像策略约束。只在具备对应运行配置的机器开启阶段。Kubernetes 与批处理互斥。
- 出现 unconfirmed 应先向调度系统和 ChipDesign 账本核对。连接超时不能证明作业已取消。调度器正常返回也不能代替工具证据。

本机开发实例使用 `docker/Dockerfile.unified-advanced` 为 `managed-eda@2` 构建单独的镜像。镜像在构建时验证 Yosys、ABC、Verilator、Cocotb、SBY、Z3、Node 和 netlistsvg。通过本机工作区清单的 `local-yosys` 条目固定 Docker 镜像 ID。来源镜像及已验证版本见 [COMPAT.md](../COMPAT.md)。综合能力以原生 `stat.rpt` 与 JSON 网表的交叉校验为准。主运行镜像仍用于普通仿真。

在 Linux 上用 `npm ci --prefix docker/unified-netlist --ignore-scripts` 读取带完整性摘要的依赖锁。Windows 上可为这个只供 Linux 镜像使用的构建目录追加 `--force`，保留 `--ignore-scripts`，以安装 Linux x64 Node 二进制包。离线构建命令如下。

```sh
docker build --pull=false --network=none --file docker/Dockerfile.unified-advanced --tag cda-eda:unified-advanced-netlistsvg102 docker/unified-netlist
```

在已批准新版高级镜像后，部署端可用 `CDA_UNIFIED_SCRATCH_NETLIST_RETRY_FROM_IMAGE_ID` 声明上一个镜像 ID。仅当受管高级流程的原理图阶段因缺少工具被阻塞，且用户重试该 Job，才允许使用新镜像。Run 原始镜像、上游阶段和输入网表保持固定，重试的发布记录同时记录实际镜像。隔离开发服务从工作区清单旁的 `netlist-retry-from-image-id.txt` 读取该设置。

## 独立仿真服务

1. 在独立 Linux 检出内提供不可变的 `EDA_DOCKER_IMAGE`、由部署系统注入的强随机 `CDA_HTTP_CLI_RUNNER_TOKEN`（至少 32 字符），使用受保护的持久工作目录。保留默认仓库内 scratch 或确保工作目录位于允许挂载的仓库内。避免将密钥放入可被容器读取的检出目录。
2. 运行 `cda-eda-runner`，默认仅在 127.0.0.1:8112 监听。外部监听需 `CDA_RUNNER_TLS_CERT`、`CDA_RUNNER_TLS_KEY` 和显式来源网段 `CDA_HTTP_CLI_RUNNER_ALLOWED_CIDRS`。使用直连或符合站点策略的受控入口。每个持久目录只允许单进程。中断中的作业恢复为 unknown，需先核对，禁止直接重复执行。
3. 在 Remote EDA Providers → Execution 登记 HTTP 端点，路径为 `/api/v3/internal/eda/http-cli-bridge`。按现有机制配置凭据引用、端点批准和探测授权。固定通过审批的 Provider 版本后在 Verify 选择。只传递与登记套件一致的参数和资产，测试文件来自执行机上的受信仓库。
4. 在 Linux 执行 `CDA_TEST_RUNNER_IMAGE="$EDA_DOCKER_IMAGE" python -m pytest -q -s tests/integration/test_standalone_compute.py` 可在进程内验证 HTTP 路由、真实 Docker 仿真、幂等提交和 results.xml。此测试不连接外部集群，也不向开发数据库发布 Run。
