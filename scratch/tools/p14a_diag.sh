#!/usr/bin/env bash
# 诊断 p14a_runs_clean.py 到底是慢还是死：看 CPU 累计、等待通道、当前打开的目录。
set -uo pipefail
PID=$(pgrep -f 'bin/python scratch/tools/p14a_runs_clean.py' | head -1)
if [ -z "$PID" ]; then
  echo "process not running"
else
  ps -o pid,etime,rss,args -p "$PID" | tail -1
  awk '{printf "utime=%s stime=%s state=%s\n", $14, $15, $3}' "/proc/$PID/stat"
  echo "wchan: $(cat "/proc/$PID/wchan" 2>/dev/null)"
  echo "最近打开的文件（判定它扫到哪个目录）:"
  ls -l "/proc/$PID/fd" 2>/dev/null | grep -c . | sed 's/^/  fd 数=/'
  readlink "/proc/$PID/cwd"
fi
echo "候选清单: $(ls -l /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p14a_expired_run_ids.txt 2>&1 | head -1)"
