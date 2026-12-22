"""Start the local ChipDesign web entry against the existing isolated API."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    opener = build_opener(ProxyHandler({}))
    with opener.open("http://127.0.0.1:8101/api/v3/health", timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("The isolated API is not ready")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8100))
    log = ROOT / "scratch" / f"edge-8100-{uuid4().hex}.log"
    env = {**os.environ, "CDA_V3_UPSTREAM": "http://127.0.0.1:8101"}
    with log.open("xb") as output:
        process = subprocess.Popen(
            [sys.executable, "scripts/serve_web.py", "--dist", "web/dist",
             "--host", "127.0.0.1", "--port", "8100", "--log-level", "warning"],
            cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=output,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
    for _ in range(30):
        if process.poll() is not None:
            raise RuntimeError(f"Web entry exited; see {log}")
        try:
            with opener.open("http://127.0.0.1:8100/api/v3/health", timeout=2) as response:
                if response.status == 200:
                    print(f"Web entry ready at http://127.0.0.1:8100 (PID {process.pid})")
                    return 0
        except (OSError, URLError):
            time.sleep(1)
    raise TimeoutError(f"Web entry did not become ready; see {log}")


if __name__ == "__main__":
    raise SystemExit(main())
