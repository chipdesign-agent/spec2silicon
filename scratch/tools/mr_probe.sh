#!/usr/bin/env bash
# 只读探测受管闭环前置：docker 镜像、凭据文件存在性（不打印密钥值）。
export HOME=/home/aw
CFG="/home/aw/.config/chipdesign-agent"
echo "--- cfg dir listing (names only) ---"
ls -1 "$CFG" 2>&1 | head -20
echo "--- env files ---"
for f in env.qianwen env.qwen; do
  if [ -f "$CFG/$f" ]; then
    sz=$(wc -c < "$CFG/$f")
    haskey=$(grep -Ec '^LLM_API_KEY=.+[^[:space:]]' "$CFG/$f")
    echo "$f size=${sz}B api_key_lines=${haskey}"
  else
    echo "$f MISSING"
  fi
done
echo "--- docker images ---"
docker images --format '{{.Repository}}:{{.Tag}}' 2>&1 | grep -Ei 'cda-eda|mysql|minio' | head
