#!/bin/bash
# 取证：ArtifactStore 的真实构造入口 + cli 里如何建 store。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
echo "=== cli.py 中 store 相关 ==="
grep -rn "Store\|store =" app/tools/eda/cli.py | head -20
echo "=== 仓库内 ArtifactStore 构造点 ==="
grep -rn "ArtifactStore(" app --include=*.py | head -20
echo "=== artifact_store 里的工厂/类方法 ==="
grep -n "def \|@classmethod\|@staticmethod" app/storage/artifact_store.py | head -40
