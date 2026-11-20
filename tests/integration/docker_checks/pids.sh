#!/bin/sh
# C-5a 资源限制：--pids-limit 生效时 fork 到上限即 EAGAIN。
python - <<'PY'
import os
import time

held = 0
try:
    while held < 600:
        pid = os.fork()
        if pid == 0:
            time.sleep(60)   # 子进程存活，父进程才会撞到 pids 上限
            os._exit(0)
        held += 1
        if held % 50 == 0:
            print(f"FORKED {held}", flush=True)
except OSError as exc:
    print(f"FORK_LIMIT_AT {held} {type(exc).__name__}: {exc}", flush=True)
else:
    print(f"FORK_LIMIT_NOT_HIT {held}", flush=True)
PY
echo "PY_EXIT=$?"
