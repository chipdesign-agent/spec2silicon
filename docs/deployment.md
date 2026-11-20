# 部署配置指南（模型凭据与环境变量）

> 范围：把 LLM 凭据交给服务进程的方式。本文只描述**部署侧**做法；变量含义见
> [`README.md`](../README.md#配置)，安全边界见 [`docs/security.md`](security.md)。

## 1. 开发环境与生产环境的区别

| 维度 | 开发环境（本机） | 生产环境 |
|---|---|---|
| 凭据位置 | WSL `$HOME/.config/chipdesign-agent/env.<来源名>` | 仓库之外：`/etc/chipdesign-agent/` 或 `$HOME/.config/chipdesign-agent/` |
| 是否入库 | 否（不放项目路径） | 否（不经 git 分发） |
| POSIX 权限 | WSL Linux 文件系统：目录 `700` / 文件 `600` | ext4/xfs 上 `600` 生效，必须校验 |
| 是否在沙箱挂载根内 | 否 | 否 |
| 适合谁用 | 本机开发，含 Docker 沙箱 | 服务部署 |

开发和生产均须外置真实凭据：沙箱把仓库根整体只读挂进容器，bind mount 无法排除单个文件。
`config/` 只保留说明，Git 忽略不是凭据保密措施；不要把秘密文件复制或链接回项目路径。

## 2. 生产部署：`scripts/provision_config.sh`

脚本职责：把凭据文件落到指定目录，设置权限，校验关键键存在，**不打印任何值**。

```bash
# 从现成文件部署（推荐：文件本身由 secret manager 生成）
sudo scripts/provision_config.sh \
  --target /etc/chipdesign-agent \
  --from "$HOME/.config/chipdesign-agent/env.qwen"

# 从环境变量生成（适合 CI/CD 从 Vault / K8s Secret 注入了变量）
LLM_MODE=record \
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1 \
LLM_API_KEY=... LLM_MODEL=... LLM_RECORD_DIR=/var/lib/chipdesign-agent/records \
  sudo -E scripts/provision_config.sh --target /etc/chipdesign-agent --from-env
```

行为与退出码：

| 场景 | 结果 |
|---|---|
| 目标已存在且未加 `--force` | 退出 **2**，拒绝覆盖 |
| 缺 `LLM_MODE` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | 退出 **3**，不生成半残文件 |
| 源文件不可读 | 退出 **4** |
| `--dry-run` | 只打印 `TARGET` / `KEYS`，不创建目录、不落盘 |
| 成功 | 目录 `700`、文件 `600`，打印 `DEPLOYED` / `PERM` / 写入的键名 |

`LLM_BASE_URL` 为空时会退回 `https://api.openai.com/v1`（国内不可达），所以脚本默认把它当必需项；
确实要用默认端点时显式加 `--allow-default-endpoint`。

## 3. 让服务进程指向它

`app/runtime/env.py` 的 `env_file_path()` 只认环境变量 `CHIPDESIGN_ENV_FILE`：

- 未设置 → 回退仓库根 `.env`（生产不该存在该文件）
- 设为空字符串 → **完全不加载**（测试/CI 隔离用）
- 设置为路径 → 加载该文件；已存在的进程环境变量优先，不被文件覆盖

systemd 示例：

```ini
[Service]
Environment=CHIPDESIGN_ENV_FILE=/etc/chipdesign-agent/.env
Environment=EDA_REQUIRE_DOCKER=1
ExecStart=/opt/chipdesign-agent/.venv/bin/python scripts/serve_api.py
User=chipdesign
Group=chipdesign
```

Docker Compose 示例（凭据不进镜像，只挂只读卷）：

```yaml
services:
  cda:
    image: chipdesign-agent:latest
    env_file: []                      # 不要用 env_file 把宿主凭据打进容器环境
    environment:
      CHIPDESIGN_ENV_FILE: /run/secrets/cda.env
    volumes:
      - cda-secrets:/run/secrets:ro
volumes:
  cda-secrets:
```

> 注意：上面是**服务本体**容器。项目自己的 EDA 沙箱（`app/runtime/isolation.py`）会把仓库根
> 只读挂进去，所以 `CHIPDESIGN_ENV_FILE` 指向的路径必须落在仓库之外，否则沙箱内可读。

## 4. 部署后校验（不要跳过）

```bash
# 只做配置探测，不发网络请求；期望 status=OK
python scripts/smoke_llm.py --json

# 需要确认端点与鉴权时，显式允许真实调用
python scripts/smoke_llm.py --json --call --require-live
```

判定标准：

- 启动日志出现 `已从 .env 读取：<键名列表>（值不回显）`，且**没有**任何值被打印；
- `status=OK` 且 `missing=[]`；
- `--call` 退出码 0。返回空正文且 `finish_reason=length` 时先调大 `LLM_MAX_TOKENS`（默认 32768），
  不要误判为鉴权失败；而“连接端点失败/read timeout”属于网络与超时配置（读超时 `LLM_TIMEOUT_S`，默认 120 秒，
  非法值直接 `ConfigurationError`），与 token 预算无关。网关/端点较慢时把它调大（实测 300 秒的必要性见
  `docs/benchmark_e1.md` §8.5），调过之后的结果需在文件名/会话里标明，不与该默认值的结果混比。

## 5. 多来源与录制目录

一个来源一个文件（`env.qianwen` / `env.qwen`），各自独立 `LLM_RECORD_DIR`：

| 变量 | 生产建议 |
|---|---|
| `LLM_RECORD_DIR` | `/var/lib/chipdesign-agent/records/<source>`，持久卷，按来源分目录 |
| 切换来源 | 改 `CHIPDESIGN_ENV_FILE`（或进程内的 `--record-dir`），不要共享录制目录 |

共享录制目录会直接报错：录制文件记录了 `model`，`record` 复用与 `replay` 都做一致性校验。

## 6. 轮换与回滚

```bash
# 轮换：先备份，再覆盖，再重启，最后校验
sudo cp -a /etc/chipdesign-agent/.env /etc/chipdesign-agent/.env.bak.$(date +%Y%m%d)
sudo scripts/provision_config.sh --target /etc/chipdesign-agent --from ./new.env --force
sudo systemctl restart chipdesign-agent
python scripts/smoke_llm.py --json
```

回滚：把 `.env.bak.*` 覆盖回去（脚本同样支持 `--force`），重启并复跑校验。
凭据从未入库，所以回滚不能依赖 git。

## 7. 禁止事项

- **不要**把凭据写进镜像（`COPY .env`）、提交进 git、或打印到日志/工单；
- **不要**用 `config/` 或项目内其他目录存放任何环境的真实凭据；
- **不要**在目标已存在时直接用 `cp` 覆盖（会丢权限、丢审计）；用脚本或 `--force`；
- **不要**把 `LLM_BASE_URL` 留空还宣称"已配置"——它会静默退回 OpenAI 官方端点。

## 8. 本机现状（2026-11-17）

| 项 | 状态 |
|---|---|
| 开发环境 | 两份完整配置已迁回 `~/.config/chipdesign-agent/`：`env.qianwen`（默认）与 `env.qwen`；逐字节复制校验一致，目录 700 / 文件 600，项目副本移除；`~/.profile` / `~/.bashrc` 仅在变量未设置时导出默认值 |
| 生产部署 | **尚未执行**；本轮只交付脚本与本文档（未在任何服务器上运行过） |
| 已验证边界 | 登录/交互 shell 的默认来源、显式 qwen 路径、显式禁用共 6 项通过；真实 EDA Docker 沙箱看不到外置文件及项目旧路径；证据 `out/p8_evidence.log` |
| 未验证项 | 本次迁移不重新调用在线模型、不复测 API 鉴权；旧 Qwen record/replay 证据见 COMPAT，不等于完整工作流验证 |
