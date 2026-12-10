#!/usr/bin/env bash
# 同源边缘入口：静态托管 web/dist + 反代到隔离统一实例（8101）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
unset CHIPDESIGN_ENV_FILE
export CDA_V3_UPSTREAM=http://127.0.0.1:8101
nohup "$HOME/.venvs/cda/bin/python" scripts/serve_web.py \
  --dist web/dist --host 127.0.0.1 --port 8100 > scratch/edge-8100.log 2>&1 &
echo "PID=$!"
sleep 4
tail -5 scratch/edge-8100.log
