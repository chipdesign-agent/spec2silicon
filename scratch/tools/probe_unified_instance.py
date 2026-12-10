"""只读探针：核对隔离统一实例的 v3 路由是否真的装配（非 404）。

令牌从启动日志里读，用完即弃：不写盘、不回显、不进报告。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
TOKEN_PATTERN = re.compile(r"^\s+(cda_lt_[A-Za-z0-9_-]+)\s*$")


def _newest_instance() -> dict:
    candidates = sorted(
        (ROOT / "scratch").glob("unified-live-*/instance.json"),
        key=lambda path: path.stat().st_mtime,
    )
    if not candidates:
        raise SystemExit("没有找到 instance.json：隔离实例未启动或已清理")
    return json.loads(candidates[-1].read_text(encoding="utf-8"))


def _token() -> str:
    log = (ROOT / "scratch" / "unified-live.log").read_text(encoding="utf-8").splitlines()
    for line in reversed(log):
        match = TOKEN_PATTERN.match(line)
        if match:
            return match.group(1)
    raise SystemExit("启动日志里没有一次性令牌（可能不是 local_token 模式）")


def main() -> int:
    state = _newest_instance()
    api = state["api"].rstrip("/")
    scope = "/".join(state["scope"])
    base = f"{api}/api/v3/workspaces/{scope}"
    headers = {"Authorization": f"Bearer {_token()}"}
    paths = [
        f"{api}/api/v3/health",
        f"{base}/overview",
        f"{base}/designs?limit=100",
        f"{base}/runs?limit=100",
        f"{base}/regression/batches",
        f"{base}/workflow-profiles",
    ]
    failures = 0
    with httpx.Client(timeout=30.0) as client:
        anonymous = client.get(f"{base}/overview")
        print(f"匿名 {base}/overview -> {anonymous.status_code}（期望 401）")
        if anonymous.status_code != 401:
            failures += 1
        for path in paths:
            response = client.get(path, headers=headers)
            body = response.text
            detail = body[:160].replace("\n", " ")
            print(f"{response.status_code}  {path}\n      {detail}")
            if response.status_code == 404:
                failures += 1
    print(json.dumps({
        "instance_suffix": state["suffix"],
        "schema": state["schema"],
        "bucket": state["bucket"],
        "api": api,
        "scope": state["scope"],
        "not_found_routes": failures,
        "status": "PASS" if failures == 0 else "FAIL",
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
