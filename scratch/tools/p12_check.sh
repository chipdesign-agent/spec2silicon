#!/bin/bash
# 检查 Phase 12 后端真实执行进度：输出文件时间戳 + 是否仍有进程在跑。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== date ==="
date -u +%Y-%m-%dT%H:%M:%SZ
echo "=== out files ==="
ls -la out/p12_* 2>/dev/null
echo "=== running processes ==="
ps -ef | grep -E "p12_backend_run|eda[.]py|openroad|yosys" | grep -v grep
echo "=== docker containers ==="
docker ps --format '{{.Names}} {{.Image}} {{.Status}}' 2>/dev/null | head -20
echo "=== backend log tail ==="
tail -c 800 out/p12_backend.err 2>/dev/null
echo
echo "=== stdout tail ==="
tail -c 800 out/p12_backend_run.out 2>/dev/null
