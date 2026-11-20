# config/（不存放真实凭据）

开发与生产凭据均须在仓库外。本机配置已迁回 WSL `~/.config/chipdesign-agent/`，一个来源一个文件：

| 文件 | 说明 |
|---|---|
| `env.qianwen` | 千问兼容端点（默认来源，`~/.profile` 指向它） |
| `env.qwen` | Qwen 来源（`qwen4-max`，公共端点 `dashscope.aliyuncs.com/compatible-mode/v1`），record/replay 已实测；录制目录 `out/records-qwen` |

模板见仓库根 [`.env.example`](../.env.example)；变量含义见 [README「配置」](../README.md#配置)。

## 三条必须知道的约束

1. **本目录不得放真实凭据**。`config/env.*` 的忽略规则保留用于防误提交，但不能阻止 Docker 读取。模板见 `.env.example`。
2. **`/mnt/c` 是 drvfs，POSIX 权限位不可控**：`chmod 600` 在这里不生效（实测显示 `-rwxrwxrwx`）。
   保护依赖 Windows 账户与文件 ACL，**不要**把 `600` 当成本目录的安全保证。
3. **本目录在 Docker 沙箱的只读挂载根内**，只读不等于不可读。外置目录权限为 `700`、文件为 `600`；
   项目内两份配置副本已移除。Windows 可从 `\\wsl.localhost\Ubuntu\home\aw\.config\chipdesign-agent` 访问。
   部署说明见 [`docs/deployment.md`](../docs/deployment.md) 与 `scripts/provision_config.sh`。

## 切换来源

```bash
bash -lc 'export CHIPDESIGN_ENV_FILE=$HOME/.config/chipdesign-agent/env.qwen; \
  cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent; \
  ~/.venvs/cda/bin/python scripts/smoke_llm.py --json'
```

`~/.profile` 与 `~/.bashrc` 只在变量未设置时选择默认来源；显式路径及空字符串（禁用加载）均保留。已有终端可重新执行 export。

换来源必须同时换 `LLM_RECORD_DIR`：录制文件里记录了 `model`，`record` 复用与 `replay` 都会校验。
