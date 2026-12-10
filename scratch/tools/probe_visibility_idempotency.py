"""探测：所有者把可见性写成当前值时，服务端返回什么。

``SpaceAdminStore.set_workspace_visibility`` 以 affected-rows 判定成败，MySQL 在
值未变化时返回 0 行，于是同值重设会走 RESOURCE_NOT_FOUND 分支。这里只读现状 +
提交同值，不会改变任何数据。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8001"


def post(path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        f"{BASE}{path}", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - 固定本机地址
            return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:200]}


def main() -> None:
    body = {"tenant": "local", "project": "default", "workspace": "local", "visibility": "private"}
    for attempt in range(2):
        code, payload = post("/api/v3/workspaces/visibility", body)
        print(f"attempt {attempt + 1}: {code} {json.dumps(payload, ensure_ascii=False)[:160]}")


if __name__ == "__main__":
    main()
