"""Restart only the identified isolated API after checking for active jobs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402

SUFFIX = "b3e9e489df33"
PID = int(sys.argv[1]) if __name__ == '__main__' else 0


def main() -> None:
    import pymysql

    instance = json.loads((ROOT / "scratch" / f"unified-live-{SUFFIX}" / "instance.json").read_text())
    if (instance["suffix"] != SUFFIX or instance["schema"] != f"cda_unified_scratch_{SUFFIX}"
        or instance["api"] != "http://127.0.0.1:8101"
        or instance["containers"]["mysql"] != f"cda-uni-mysql-{SUFFIX}"):
        raise RuntimeError("Unexpected isolated instance")
    args = Path(f"/proc/{PID}/cmdline").read_bytes().decode().strip("\0").split("\0")
    if ("scratch/tools/serve_unified_isolated.py" not in args or SUFFIX not in args
        or "8101" not in args or "--keep-containers" not in args):
        raise RuntimeError("API process identity changed")
    mysql = container_info(instance["containers"]["mysql"])
    env = dict(item.split("=", 1) for item in mysql["Config"]["Env"] if "=" in item)
    port = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0]
    if port["HostIp"] != "127.0.0.1":
        raise RuntimeError("Unexpected database binding")
    with pymysql.connect(host="127.0.0.1", port=int(port["HostPort"]), user="root",
                         password=env["MYSQL_ROOT_PASSWORD"], database=instance["schema"]) as db:
        with db.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM platform_jobs WHERE state IN ('QUEUED','RUNNING','CANCELING')")
            if cur.fetchone()[0]:
                raise RuntimeError("Active platform jobs; API restart deferred")
            cur.execute("SELECT run_id FROM platform_orfs_runs WHERE status IN ('pending','running')")
            active = {row[0] for row in cur.fetchall()}
            if active:
                raise RuntimeError("Other active physical runs; API restart deferred")
    os.kill(PID, signal.SIGTERM)
    deadline = time.monotonic() + 60
    while Path(f"/proc/{PID}/stat").exists():
        try:
            if Path(f"/proc/{PID}/stat").read_text().split()[2] == "Z":
                break
        except FileNotFoundError:
            break
        if time.monotonic() > deadline:
            raise TimeoutError("Isolated API did not stop gracefully")
        time.sleep(0.5)
    os.execv(sys.executable, [sys.executable, '-m', 'scratch.tools.start_physical_api', '--supervise'])


if __name__ == "__main__":
    main()
