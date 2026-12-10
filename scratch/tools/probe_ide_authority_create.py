"""判定 404 归因：用 UI 的真实请求头创建 Design，再读 IDE 双草稿契约。

浏览器验收看到的 "Source draft is not enabled" 来自 404 RESOURCE_NOT_FOUND。
先前的 seed 用 ``Accept: application/json`` 建了 legacy authority 的设计，
而产品 UI 走 ``application/vnd.chipdesign.ide.v1+json``。两者是否走不同分支，
只能实测，不能推断。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8001"
IDE_ACCEPT = "application/vnd.chipdesign.ide.v1+json"
ROOT = "/api/v3/workspaces/local/default/local"


def call(method: str, path: str, body: dict | None = None, accept: str = IDE_ACCEPT) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Accept": accept}
    if data is not None:
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = uuid.uuid4().hex
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - 固定本机地址
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:200]}


def main() -> None:
    key = f"probe{uuid.uuid4().hex[:6]}"
    status, created = call(
        "POST", f"{ROOT}/designs",
        {"design_key": key, "top_module": "fifo", "display_name": "Authority probe"},
    )
    print("create(IDE accept):", status, json.dumps(created, ensure_ascii=False)[:220])
    if status not in (200, 201):
        return
    design_id = created["design_id"]
    for path, label in (
        (f"/designs/{design_id}", "detail"),
        (f"/designs/{design_id}/draft", "source_draft"),
        (f"/designs/{design_id}/structure/draft", "structure_draft"),
    ):
        code, payload = call("GET", f"{ROOT}{path}")
        brief = json.dumps(payload, ensure_ascii=False)[:200]
        print(f"{label}: {code} {brief}")


if __name__ == "__main__":
    main()
