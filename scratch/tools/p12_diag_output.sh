#!/bin/bash
# 取证：确认 wsl 下脚本执行与输出通道本身是通的（排除 PowerShell 吞输出）。
set -uo pipefail
echo "MARK-begin"
ls -la /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/eda.py
wc -l /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/eda.py
grep -n "ArtifactStore" /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/eda.py | head
echo "MARK-end rc=$?"
