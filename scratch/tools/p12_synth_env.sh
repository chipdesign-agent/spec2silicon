#!/bin/bash
# 取证：synth run 的 environment.json 真实结构（yosys 版本原始输出）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
SYNTH=$(~/.venvs/cda/bin/python -c \
  "import json;print(json.load(open('out/p12_synth.json'))['run_id'])")
A="$REPO/artifacts/$SYNTH"
echo "=== environment.json 原文 ==="
cat "$A"/environment/v0001/*.json
echo
echo "=== execution.json 里的命令与退出码 ==="
~/.venvs/cda/bin/python - "$A" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
for name in ("execution", "isolation"):
    p = next((root / name / "v0001").glob("*.json"), None)
    if not p:
        continue
    d = json.loads(p.read_text("utf-8"))
    print(f"--- {name} ---")
    for key in ("command", "argv", "args", "exit_code", "timed_out", "duration_s",
                "stdout_bytes", "image", "docker_image"):
        if key in d:
            print(f"  {key} = {d[key]}")
    if name == "execution":
        print("  keys =", sorted(d))
PY
