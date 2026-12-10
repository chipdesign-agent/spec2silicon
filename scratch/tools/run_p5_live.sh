#!/usr/bin/env bash
# P5 live 闭环启动器：后台跑单个 bug 的 live 全链，日志落 scratch/p5_live_run.log。
# 只读本机凭据文件（脚本内不回显密钥）；EDA 绝对路径，避免继承 PATH 空格静默退出。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
mkdir -p scratch
BUG="${1:-bug_write_when_full.sv}"
LOG="scratch/p5_live_run.log"
: > "$LOG"
export HOME=/home/aw
export PATH="/home/aw/.local/eda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
setsid nohup env PYTHONPATH=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent HOME=/home/aw \
  /home/aw/.venvs/cda/bin/python -m scratch.tools.p5_live_e2e "$BUG" > "$LOG" 2>&1 < /dev/null &
echo "STARTED_PID=$!"
echo "LOG=$LOG BUG=$BUG"
