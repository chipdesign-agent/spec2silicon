#!/bin/bash
# 打印后端 openroad 执行回执的真实字段与错误文本。
RUN=${1:-run-20261213T125313Z-1da0dcbcdaa54a548ed6eef13672d43c}
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/"$RUN" || exit 1
python3 - <<'PY'
import glob, json
path = [p for p in glob.glob("openroad_execution/v0001/*") if "meta.json" not in p][0]
d = json.load(open(path))
print("top-level keys:", list(d))
print(json.dumps({k: v for k, v in d.items() if k not in ("stdout", "stderr", "argv")},
                 ensure_ascii=False, indent=1)[:1500])
for key in ("stdout", "stderr", "output", "log"):
    val = d.get(key)
    if isinstance(val, str) and val:
        print(f"--- {key} tail ---")
        print(val[-3000:])
argv = d.get("argv") or d.get("cmd")
print("--- argv ---", argv)
PY
