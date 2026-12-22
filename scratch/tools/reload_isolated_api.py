"""Gracefully reload the existing isolated API while retaining its storage."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SUFFIX = "b3e9e489df33"
STATE = ROOT / f"scratch/unified-live-{SUFFIX}/instance.json"


def arguments(pid: int) -> list[str]:
    try:
        return (Path("/proc") / str(pid) / "cmdline").read_bytes().decode().rstrip("\0").split("\0")
    except (OSError, UnicodeError):
        return []


def api_pid() -> int:
    matches = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        args = arguments(int(entry.name))
        script = 2 if args[1:2] == ["-u"] else 1
        if (len(args) > script and Path(args[script]).name == "serve_unified_isolated.py"
                and "--keep-containers" in args and "--suffix" in args
                and args[args.index("--suffix") + 1] == SUFFIX
                and "--port" in args and args[args.index("--port") + 1] == "8101"):
            try:
                # WSL can render a DrvFS cwd link without the mount prefix.
                # Compare the files rather than resolving that link as text.
                cwd = entry / "cwd"
                same_checkout = cwd.samefile(ROOT) and (cwd / args[script]).samefile(
                    ROOT / "scratch/tools/serve_unified_isolated.py"
                )
            except FileNotFoundError:
                continue
            if not same_checkout:
                raise RuntimeError("API process belongs to another checkout")
            matches.append(int(entry.name))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one matching API process, found {len(matches)}")
    return matches[0]


def inspect_database(state: dict) -> dict[str, int]:
    import pymysql

    result = subprocess.run(
        ["docker", "inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", state["containers"]["mysql"]],
        check=True, capture_output=True, text=True, timeout=20,
    )
    password = next(line.partition("=")[2] for line in result.stdout.splitlines()
                    if line.startswith("MYSQL_ROOT_PASSWORD="))
    with pymysql.connect(host="127.0.0.1", port=state["mysql_port"], user="root", password=password,
                         database=state["schema"], connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            queries = {
                "active_jobs": "SELECT COUNT(*) FROM platform_jobs WHERE state IN ('QUEUED','PREPARING','RUNNING','FINALIZING')",
                "active_leases": "SELECT COUNT(*) FROM platform_resource_leases WHERE released_at IS NULL",
                "active_orfs": "SELECT COUNT(*) FROM platform_orfs_runs WHERE status IN ('pending','running')",
                "orfs_records": "SELECT COUNT(*) FROM platform_orfs_runs",
            }
            counts = {}
            for name, query in queries.items():
                cursor.execute(query)
                counts[name] = int(cursor.fetchone()[0])
            return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if state["suffix"] != SUFFIX or state["api"] != "http://127.0.0.1:8101":
        raise RuntimeError("Unexpected instance state")
    pid = api_pid()
    counts = inspect_database(state)
    print(f"API PID {pid}; storage checks {counts}", flush=True)
    if any(counts[key] for key in ("active_jobs", "active_leases", "active_orfs")):
        raise RuntimeError("Active work exists; reload deferred")
    if not args.apply:
        return
    from scripts.workspace_eda import workspace_eda_images

    # Keep the existing instance settings, including feature flags. Pass
    # them to the replacement process without printing or persisting them.
    running_env = dict(
        os.fsdecode(item).split("=", 1)
        for item in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
        if b"=" in item
    )
    workspace_eda_images(running_env)
    # Recheck immediately before signaling. The existing process was started with --keep-containers.
    if api_pid() != pid or inspect_database(state) != counts:
        raise RuntimeError("API process changed")
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + 75
    while arguments(pid):
        if time.monotonic() > deadline:
            raise TimeoutError("Graceful shutdown timed out; no forced termination performed")
        time.sleep(0.5)
    # Worker sessions expire naturally after 30 seconds. Do not revoke a session
    # by stable worker ID, which could invalidate a newer process generation.
    time.sleep(31)
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8101))
    subprocess.run([sys.executable, "-m", "scratch.tools.start_physical_api"], cwd=ROOT,
                   env=running_env, check=True, timeout=180)
    with urllib.request.urlopen("http://127.0.0.1:8101/openapi.json", timeout=10) as response:
        paths = json.load(response)["paths"]
    if "/api/v3/workspaces/{tenant}/{project}/{workspace}/task-resources" not in paths:
        raise RuntimeError("Reloaded API lacks task-resources route")
    after = inspect_database(state)
    print(f"Reloaded API PID {api_pid()}; storage checks {after}; resource route present", flush=True)
    if after["orfs_records"] != counts["orfs_records"]:
        raise RuntimeError("ORFS record count changed during reload; inspect concurrent activity")


if __name__ == "__main__":
    main()
