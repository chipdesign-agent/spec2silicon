#!/usr/bin/env bash
# 受管 Runtime 四样本闭环：在一次性隔离栈（真 MySQL+MinIO+v3+统一 Worker+cda-eda 受管容器）
# 内进程内跑 mr_four_sample.run()。日志落 scratch/mr-four.log；实时库不参与。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
unset CHIPDESIGN_ENV_FILE
export HOME=/home/aw
mkdir -p scratch
export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
SUFFIX="$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
echo "SUFFIX=$SUFFIX"
LOG="$(pwd)/scratch/mr-four.log"
: > "$LOG"
setsid nohup "$HOME/.venvs/cda/bin/python" scratch/tools/serve_unified_isolated.py \
  --port 8111 --suffix "$SUFFIX" \
  --driver scratch.tools.mr_four_sample:run \
  </dev/null >"$LOG" 2>&1 &
echo "PID=$! LOG=$LOG"
