"""为 Phase 1.1 浏览器验收准备"他人共享工作区"场景（可重复执行）。

不得靠 mock 得到真实身份边界：本脚本只调用产品自己的 store 与 HTTP 接口，
不绕过任何授权判定。

步骤：
 1) 以 ``user:peer-accept`` 为所有者建工作区；
 2) 临时给本地身份一条该工作区的 developer 绑定（等价于所有者自行授权）；
 3) **完全走产品 UI 的请求形状**（IDE 媒体类型 + 幂等键 + 文件级写入口）建
    Design、写 RTL、提交 Revision；用 ``application/json`` 建出来的是 legacy
    authority 的设计，双草稿契约会 404，验收结论会被数据形状而非产品行为污染；
 4) 设为 shared，并删除第 2 步的临时绑定 —— 本地身份最终只剩共享读者。

在已配好环境变量的 v3 容器内执行（仓库已绑到 /repo）：
    docker exec cda-v3 /opt/eda/env/bin/python /repo/scratch/tools/seed_shared_acceptance.py
"""

from __future__ import annotations

import os
import uuid

import httpx

from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.security.authorization import WorkspaceVisibility
from app.security.scope import Role

TENANT, PROJECT = "local", "default"
PEER = "user:peer-accept"
LOCAL = "user:local"
WS = os.environ.get("ACCEPT_WS", "peer-shared")
BASE = os.environ.get("ACCEPT_BASE", "http://127.0.0.1:8001")
DESIGN_KEY = os.environ.get("ACCEPT_DESIGN", "peerfifoide")
RTL = "module fifo(input logic clk, input logic rst, input logic wr_en);\nendmodule\n"


def main() -> int:
    settings = PlatformSettings.from_env()
    if settings is None:
        raise SystemExit("缺少 MySQL 平台库配置，无法准备验收数据")
    spaces = SpaceAdminStore(PlatformDatabase(settings))
    try:
        scope = spaces.create_workspace(TENANT, PROJECT, WS, PEER, "Peer shared space")
        print("workspace created:", scope.scope_key)
    except Exception as exc:  # 已有同名空间时复用，保证脚本可重跑
        print("workspace reuse:", type(exc).__name__, exc)
        scope = spaces.resolve_workspace(TENANT, PROJECT, WS)
    spaces.upsert_membership(PEER, scope, Role.DEVELOPER)
    spaces.upsert_membership(LOCAL, scope, Role.DEVELOPER)
    # private 工作区对非所有者本就不可见（见 AuthorizationService._visibility），
    # 先转共享再走产品路径写内容；最后撤掉本地身份的直接绑定，只留共享读者。
    # 重跑时已是 shared：``set_workspace_visibility`` 走 affected-rows 语义，
    # 写回相同值会报 0 行变更，这里先读现状避免误判为失败。
    current = spaces.get_workspace(scope)
    if current is None or current.visibility is not WorkspaceVisibility.SHARED:
        spaces.set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    print("visibility:", None if current is None else current.visibility)

    api = httpx.Client(
        base_url=BASE, timeout=60.0,
        headers={"Accept": "application/vnd.chipdesign.ide.v1+json"},
    )
    root = f"/api/v3/workspaces/{TENANT}/{PROJECT}/{WS}"

    def post(path: str, payload: dict) -> httpx.Response:
        """IDE 契约的写入口：幂等键每次新生成，重放语义由服务端自己判。"""
        return api.post(f"{root}{path}", json=payload,
                        headers={"Idempotency-Key": uuid.uuid4().hex})

    created = post("/designs", {
        "schema": 1, "design_key": DESIGN_KEY, "top_module": "fifo",
        "display_name": "Peer FIFO (IDE)",
    })
    print("design create:", created.status_code, created.text[:180])
    if created.status_code == 409:
        # 已有同名 design_key：复用既有条目，保证脚本可重跑。
        listing = api.get(f"{root}/designs?limit=50")
        print("reuse lookup:", listing.status_code)
        design_id = next(
            item["design_id"] for item in listing.json()["items"]
            if item["design_key"] == DESIGN_KEY
        )
    else:
        created.raise_for_status()
        design_id = str(created.json()["design_id"])

    draft = api.get(f"{root}/designs/{design_id}/draft")
    print("draft read:", draft.status_code)
    draft.raise_for_status()
    saved = api.put(
        f"{root}/designs/{design_id}/files/rtl%2Ffifo.sv",
        json={"schema": 1, "text": RTL, "role": "source"},
        headers={"If-Match": draft.headers["ETag"]},
    )
    print("file write:", saved.status_code, saved.text[:180])
    saved.raise_for_status()
    source = api.get(f"{root}/designs/{design_id}/draft").json()
    structure = api.get(f"{root}/designs/{design_id}/structure/draft").json()
    committed = post(f"/designs/{design_id}/revisions", {
        "schema": 1, "message": "acceptance seed",
        "source": {"version": source["source_version"], "checksum": source["checksum"]},
        "structure": {"version": structure["structure_version"], "checksum": structure["checksum"]},
    })
    print("revision commit:", committed.status_code, committed.text[:180])

    spaces.remove_membership(LOCAL, scope)

    for item in api.get("/api/v3/spaces").json()["items"]:
        if item.get("workspace") == WS:
            print("spaces entry:", item)
    print("designs as local:", api.get(f"{root}/designs").status_code)
    reread = api.get(f"{root}/designs/{design_id}/draft")
    print("draft as local:", reread.status_code)
    print("write as local:", api.put(
        f"{root}/designs/{design_id}/files/rtl%2Ffifo.sv",
        json={"schema": 1, "text": RTL, "role": "source"},
        headers={"If-Match": reread.headers.get("ETag", "*")},
    ).status_code)
    print("design_id:", design_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
