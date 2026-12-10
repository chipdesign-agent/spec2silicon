"""实测：把已有成员绑定的工作区改回 private 后，发现性与读权限是否还一致。

浏览器验收只覆盖了 shared 的情况。真正的边界是“先授权、后转私有”：
``SpaceAdminStore.list_spaces`` 的成员查询不过滤可见性，而
``AuthorizationService._visibility`` 对 private 只认所有者/特批。两者若不
一致，用户会在空间列表里看到一个点进去处处 404 的条目。

脚本会在结束时把状态复原（撤销本地绑定、恢复 shared），不改内容数据。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.security.authorization import WorkspaceVisibility
from app.security.scope import ResourceScope, Role

TENANT, PROJECT, WS = "local", "default", "peer-shared"
LOCAL = "user:local"
OWNER = "user:peer-accept"
BASE = "http://127.0.0.1:8001"


def get(path: str) -> tuple[int, dict]:
    req = urllib.request.Request(f"{BASE}{path}", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - 固定本机地址
            return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:160]}


def main() -> None:
    settings = PlatformSettings.from_env()
    if settings is None:
        raise SystemExit("缺少 MySQL 平台库配置")
    spaces = SpaceAdminStore(PlatformDatabase(settings))
    scope = ResourceScope.workspace_scope(TENANT, PROJECT, WS, OWNER)
    try:
        spaces.upsert_membership(LOCAL, scope, Role.DEVELOPER)
        spaces.set_workspace_visibility(scope, WorkspaceVisibility.PRIVATE)
        code, payload = get("/api/v3/spaces")
        entry = next((item for item in payload.get("items", []) if item.get("workspace") == WS), None)
        print(f"after private: spaces {code} entry={entry}")
        dcode, dbody = get(f"/api/v3/workspaces/{TENANT}/{PROJECT}/{WS}/designs")
        print(f"designs read: {dcode} {json.dumps(dbody, ensure_ascii=False)[:120]}")
    finally:
        spaces.remove_membership(LOCAL, scope)
        spaces.set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        code, payload = get("/api/v3/spaces")
        entry = next((item for item in payload.get("items", []) if item.get("workspace") == WS), None)
        print(f"restored: spaces {code} entry={entry}")


if __name__ == "__main__":
    main()
