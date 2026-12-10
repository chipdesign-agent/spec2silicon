#!/usr/bin/env bash
# 启动一次性统一隔离实例（专用 cda_unified_scratch_* 库/桶），日志落到 scratch/unified-live.log。
# 不读取、不修改仓库外的用户凭据之外的任何文件；实时 cda_test / cda_main 不参与。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
unset CHIPDESIGN_ENV_FILE
mkdir -p scratch
# IDE 列表游标签名密钥：本机随机生成、不回显、不落仓库（一次性隔离实例专用）。
export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
echo "CDA_IDE_CURSOR_KEY set: ${#CDA_IDE_CURSOR_KEY} chars"
nohup "$HOME/.venvs/cda/bin/python" scratch/tools/serve_unified_isolated.py \
  --port 8101 > scratch/unified-live.log 2>&1 &
echo "PID=$!"
sleep 5
tail -5 scratch/unified-live.log
