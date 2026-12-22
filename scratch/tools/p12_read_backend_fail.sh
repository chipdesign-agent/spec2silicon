#!/bin/bash
# 读取后端真实失败日志：openroad 退出码与 report_router.rpt 尾部报错。
RUN=${1:-run-20261213T125313Z-1da0dcbcdaa54a548ed6eef13672d43c}
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/"$RUN" || exit 1
echo "=== 目录 ==="
ls
echo "=== openroad execution 回执 ==="
python3 - <<'PY'
import glob, json
p = glob.glob("openroad_execution/v0001/*.json")
d = json.load(open(p[0]))
for k in ("command_key", "argv", "exit_code", "timed_out", "duration_s"):
    print(k, "=", d.get(k))
out = d.get("stdout") or ""
err = d.get("stderr") or ""
print("--- stdout tail ---")
print(out[-2500:])
print("--- stderr tail ---")
print(err[-1500:])
PY
echo "=== report_router.rpt 尾部（即 openroad -log） ==="
f=$(ls report_router_rpt/v0001/report_router.rpt 2>/dev/null || ls report_router_rpt/v0001/* | grep -v meta)
tail -n 60 "$f"
