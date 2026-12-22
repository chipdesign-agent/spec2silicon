#!/usr/bin/env bash
# P6-e：保留已造好的 56 Run / 161 事件，只换 API 进程（票据 issuer 需改为 local 口径）。
# 必须 kill -9：SIGTERM 会走 finally 的 cleanup()，docker rm -f 掉自建库容器 = 删掉数据。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
UV=/home/aw/.local/bin/uv
PY=/home/aw/.venvs/cda/bin/python
LOG="$PWD/scratch/tools/p6e-stack.log"
KEYFILE="$PWD/scratch/tools/p6e-cursor-key.txt"

echo "== ruff =="
"$UV" tool run --offline ruff check \
  scratch/tools/serve_unified_isolated.py scratch/tools/p6e_seed_driver.py \
  scratch/unified_h_browser.py scratch/tools/p6e_api_proof.py 2>&1 | tail -n 12

echo "== 留存第一轮日志 =="
[ -s "$PWD/scratch/tools/p6e-stack.round1.log" ] || cp "$LOG" "$PWD/scratch/tools/p6e-stack.round1.log"
: > "$LOG"

echo "== 换进程（容器不动） =="
PIDS="$(pgrep -f serve_unified_isolated || true)"
echo "旧 pid=[${PIDS:-none}]"
[ -n "${PIDS:-}" ] && kill -9 $PIDS 2>/dev/null
sleep 3
LEFT="$(pgrep -f serve_unified_isolated || true)"
echo "剩余=[${LEFT:-none}]"
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'cda-uni-' || { echo "!! 容器丢失"; exit 1; }

echo "== 游标签名密钥（跨重启保持稳定，已存在则沿用） =="
[ -s "$KEYFILE" ] || python3 -c 'import secrets; print(secrets.token_hex(32))' > "$KEYFILE"
export CDA_IDE_CURSOR_KEY="$(cat "$KEYFILE")"

echo "== 同 suffix 重启 =="
# 上个进程是 kill -9 退出的，Worker 会话行（默认租期 30s）还没过期；提前建 loop 会撞
# CONFLICT「该 Worker 已有有效会话」，先等租约自然到期。
sleep 35
setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port 8101 --suffix 1d68637d0302 \
  --driver scratch.tools.p6e_seed_driver:run --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
sleep 5
for i in $(seq 1 24); do
  sleep 10
  if ! pgrep -f serve_unified_isolated >/dev/null; then
    echo "进程已退出 t=$((i*10))s"; tail -n 25 "$LOG" | cut -c1-200; exit 1
  fi
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 http://127.0.0.1:8100/ 2>/dev/null || echo 000)
  if grep -q '一次性测试会话入口' "$LOG"; then echo "票据已签 t=$((i*10))s edge=$code"; break; fi
  [ $((i % 3)) -eq 0 ] && echo "存活 t=$((i*10))s edge=$code"
done
echo "== 关键行 =="
grep -E '复用|基础 schema|统一 DDL|种子|一次性测试会话入口|启动完成|Traceback|Error|error' "$LOG" | tail -n 12 | cut -c1-220
