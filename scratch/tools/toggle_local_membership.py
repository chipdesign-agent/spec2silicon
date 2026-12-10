"""验收辅助：授予/回收本地身份在 peer-shared 上的工作区直接绑定。

场景：会话已经加载完成（前端据此放行写入），随后服务端绑定被回收，此时的写入
必须拿到真实的 403 并被界面按权限语义显示出来。只动 platform_memberships 里
本地身份自己这一行，不触碰任何内容数据。

用法（容器内）：
    docker exec cda-v3 /opt/eda/env/bin/python /repo/scratch/tools/toggle_local_membership.py grant|revoke
"""

from __future__ import annotations

import sys

from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.security.scope import ResourceScope, Role

TENANT, PROJECT, WS = "local", "default", "peer-shared"
LOCAL = "user:local"


def main() -> int:
    action = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
    if action not in {"grant", "revoke"}:
        raise SystemExit("用法: toggle_local_membership.py grant|revoke")
    settings = PlatformSettings.from_env()
    if settings is None:
        raise SystemExit("缺少 MySQL 平台库配置")
    spaces = SpaceAdminStore(PlatformDatabase(settings))
    scope = ResourceScope.workspace_scope(TENANT, PROJECT, WS, "user:peer-accept")
    if action == "grant":
        spaces.upsert_membership(LOCAL, scope, Role.DEVELOPER)
    else:
        spaces.remove_membership(LOCAL, scope)
    print(f"{action} done; rows:", [
        (item.subject, item.role, item.scope_key)
        for item in spaces.list_members(scope)
    ])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
