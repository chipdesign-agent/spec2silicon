#!/usr/bin/env bash
# 兼容入口：安装 WSL 内的 EDA 链（免 sudo）
#
# 本脚本原为 Phase 0 的初版实现，其中两条路径在 Phase 2 被实测证伪：
#   1. https://micro.mamba.pm 在本机被墙（OpenSSL SSL_ERROR_SYSCALL）；
#   2. 系统没有 bzip2，`tar -xj` 解 conda 包必失败。
# 因此真正的实现在 scripts/bootstrap_eda.sh（镜像取包 + Python bz2 解包 + ~/.mambarc 放宽超时），
# 这里只保留同名入口，避免文档里的旧命令变成陷阱。
#
# 用法：
#   wsl -d Ubuntu -e bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scripts/setup_wsl_env.sh
#
# 可用环境变量覆盖：ENV_PREFIX / MAMBA_ROOT / VERILATOR_VERSION / PY_VERSION / COCOTB_VERSION
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "注意：setup_wsl_env.sh 已委托给 bootstrap_eda.sh（Phase 2 实测路径）。" >&2
exec bash "$HERE/bootstrap_eda.sh" "$@"
