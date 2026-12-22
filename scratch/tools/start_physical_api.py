"""Start and monitor the existing isolated API without logging bootstrap credentials."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / f"scratch/unified-live-b3e9e489df33/physical-api-start-{uuid4().hex}.log"


def supervise() -> None:
    from scripts.workspace_eda import workspace_eda_images

    env = dict(os.environ, EDA_ISOLATION="docker", EDA_REQUIRE_DOCKER="1")
    env.setdefault("CDA_RESOURCE_PROFILE", "large")
    env.setdefault("EDA_DOCKER_CPUS", "8")
    env.setdefault("EDA_DOCKER_MEMORY", "25088m")
    env.setdefault("EDA_DOCKER_PIDS_LIMIT", "1024")
    env.update(workspace_eda_images(env))
    env["CDA_DEV_SHARE_WORKSPACE_TOOLCHAIN"] = "1"
    # Unified Worker checks the released lease and archives the evidence before reaping.
    env.setdefault("CDA_SANDBOX_REAP_GRACE_S", "0")
    if catalogue_path := env.get("CDA_COMPUTE_FILE"):
        catalogue = Path(catalogue_path)
        from app.scheduling.compute import load_bindings

        for binding in load_bindings(catalogue):
            if binding.scope == "local/default/dev" and binding.environment.environment_id == "local-yosys":
                binding.require_ready()
                if binding.environment.image_digest != env["CDA_LOCAL_ADVANCED_IMAGE_ID"]:
                    raise RuntimeError("The local-yosys binding does not match the Compose synthesis image")
        previous = catalogue.with_name("netlist-retry-from-image-id.txt")
        if previous.is_file():
            env.setdefault("CDA_UNIFIED_SCRATCH_NETLIST_RETRY_FROM_IMAGE_ID",
                           previous.read_text(encoding="utf-8").strip())
    from app.runtime.isolation import eda_executor

    # 在启动 API 前验证物理试跑的隔离条件，避免接收无法执行的任务。
    eda_executor(trusted=False, env=env)
    proc = subprocess.Popen([sys.executable, "scratch/tools/serve_unified_isolated.py", "--host", "127.0.0.1",
        "--port", "8101", "--cpus", "2", "--memory-mib", "3072", "--suffix", "b3e9e489df33",
        "--keep-containers", "--keep-live"], cwd=ROOT, stdin=subprocess.DEVNULL,
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    assert proc.stdout is not None
    tracing = False
    with LOG.open("x", encoding="utf-8", buffering=1) as log:
        log.write(f"API process {proc.pid}\n")
        for line in proc.stdout:
            if "Traceback (most recent call last):" in line:
                tracing = True
                log.write("Traceback\n")
            elif tracing:
                frame = re.search(r'File "([^"]+)", line (\d+)', line)
                error = re.match(r"^([\w.]+(?:Error|Exception)):", line)
                if frame:
                    log.write(f"  {frame.group(1)}:{frame.group(2)}\n")
                if error:
                    log.write(f"  {error.group(1)}\n")
                    tracing = False
        log.write(f"API exit {proc.wait()}\n")


def main() -> None:
    if "--supervise" in sys.argv:
        supervise()
        return
    from scripts.workspace_eda import workspace_eda_images

    workspace_eda_images()
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8101))
    proc = subprocess.Popen([sys.executable, "-m", "scratch.tools.start_physical_api", "--supervise"], cwd=ROOT,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("API supervisor stopped; inspect the sanitized status log")
        try:
            with urllib.request.urlopen("http://127.0.0.1:8101/openapi.json", timeout=2) as response:
                paths = json.load(response)["paths"]
            if any(path.endswith("/risk-review") for path in paths):
                print(f"Physical review route ready; supervisor PID {proc.pid}", flush=True)
                return
            raise RuntimeError("API started without the physical review route")
        except (OSError, urllib.error.URLError, TimeoutError):
            pass
        time.sleep(1)
    raise TimeoutError("API startup timed out; inspect the sanitized status log")


if __name__ == "__main__":
    main()
