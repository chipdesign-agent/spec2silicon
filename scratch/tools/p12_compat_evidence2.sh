#!/bin/bash
# 取证：综合 run 的探测回执（yosys/netlistsvg 原始输出）+ PDK 输入 checksum。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
SYNTH=$(~/.venvs/cda/bin/python -c \
  "import json;print(json.load(open('out/p12_synth.json'))['run_id'])")
A="$REPO/artifacts/$SYNTH"
echo "synth run = $SYNTH"
ls "$A"
echo "########## 综合 run environment.json ##########"
~/.venvs/cda/bin/python - "$A" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
env = next((root / "environment" / "v0001").glob("*.json"))
d = json.loads(env.read_text("utf-8"))
for tool, item in d.items():
    print(f"--- {tool} --- status={item.get('status')} reason={item.get('reason')}")
    for line in str(item.get("raw_output") or "").splitlines()[:4]:
        print(f"  | {line}")
PY
echo "########## PDK 输入 checksum（scratch/pdk/ihp-sg13g2） ##########"
find scratch/pdk/ihp-sg13g2 -maxdepth 2 -type f | sort | while read -r f; do
  printf '%s  %10s  %s\n' "$(sha256sum "$f" | cut -c1-64)" "$(wc -c < "$f")" "$f"
done
echo "########## 后端 config 引用的文件与 PDK 来源 ##########"
cat examples/fifo/backend/pdk.ihp-sg13g2.json
