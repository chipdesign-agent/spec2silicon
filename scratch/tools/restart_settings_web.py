"""仅重启当前静态前端入口，保留原参数和环境，不触碰 API 与存储。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
PORT = 8100


def listener() -> int | None:
    result = subprocess.run(["ss", "-ltnp", f"sport = :{PORT}"],
                            capture_output=True, text=True, check=True, timeout=10)
    pids = set(re.findall(r"pid=(\d+)", result.stdout))
    if len(pids) > 1:
        raise RuntimeError("端口对应多个进程，拒绝重启")
    return int(next(iter(pids))) if pids else None


def main() -> None:
    pid = listener()
    if pid is None:
        raise RuntimeError("当前前端入口未监听，未猜测启动配置")
    proc = Path("/proc") / str(pid)
    args = proc.joinpath("cmdline").read_bytes().decode().rstrip("\0").split("\0")
    if "scripts/serve_web.py" not in args or "--port" not in args or args[args.index("--port") + 1] != str(PORT):
        raise RuntimeError("监听进程不是预期的前端服务")
    if not proc.joinpath("cwd").samefile(ROOT):
        raise RuntimeError("前端服务属于其他工作区")
    env = dict(os.fsdecode(item).split("=", 1) for item in proc.joinpath("environ").read_bytes().split(b"\0") if b"=" in item)
    if listener() != pid:
        raise RuntimeError("监听进程发生变化")
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + 20
    while listener() is not None:
        if time.monotonic() > deadline:
            raise TimeoutError("前端未正常退出，不进行强制终止")
        time.sleep(0.2)
    log = ROOT / "scratch" / f"settings-web-restart-{uuid4().hex}.log"
    with log.open("x", encoding="utf-8") as output:
        replacement = subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=output, start_new_session=True)
    expected = ROOT.joinpath("web/dist/index.html").read_bytes()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if replacement.poll() is not None:
            raise RuntimeError(f"前端启动失败，检查 {log.name}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/settings", timeout=2) as response:
                served = response.read()
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/v3/health", timeout=2) as response:
                health_status = response.status
            if served != expected:
                raise RuntimeError("入口资源与最新 dist 不一致")
            print(json.dumps({"old_pid": pid, "new_pid": replacement.pid, "port": PORT,
                              "index_sha256": hashlib.sha256(served).hexdigest(),
                              "health_status": health_status, "api_restarted": False}))
            return
        except OSError:
            time.sleep(0.3)
    raise TimeoutError("前端启动或反代健康检查超时")


if __name__ == "__main__":
    main()
