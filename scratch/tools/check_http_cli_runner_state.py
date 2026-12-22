"""Inspect runner configuration presence without printing secret values."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        raise SystemExit("usage: check_http_cli_runner_state.py PID")
    env_path = Path("/proc") / sys.argv[1] / "environ"
    entries = env_path.read_bytes().split(bytes([0]))
    values = {
        item.split(b"=", 1)[0].decode("ascii", errors="replace"):
        item.split(b"=", 1)[1].decode("utf-8", errors="replace")
        for item in entries if b"=" in item
    }
    work_root = Path(values["CDA_WORK_DIR"]) if values.get("CDA_WORK_DIR") else None
    jobs = (work_root or Path(__file__).resolve().parents[2] / "scratch") / "http-cli-runner" / "jobs"
    job_dirs = sorted(path.name for path in jobs.iterdir() if path.is_dir()) if jobs.is_dir() else []
    print(json.dumps({
        "runner_enabled": values.get("CDA_HTTP_CLI_RUNNER_ENABLED") == "1",
        "runner_token_present": bool(values.get("CDA_HTTP_CLI_RUNNER_TOKEN")),
        "work_dir_configured": work_root is not None,
        "jobs_directory_exists": jobs.is_dir(),
        "job_directory_count": len(job_dirs),
        "recent_job_names": job_dirs[-3:],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
