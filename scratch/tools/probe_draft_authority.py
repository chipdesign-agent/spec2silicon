"""只读巡检：确认 UI 正常创建的 Design 是否具备独立草稿 authority。

浏览器验收在 peer-shared 的 Design 上看到 "Source draft is not enabled"
（实际是 404 RESOURCE_NOT_FOUND），需要判定这是「按设计的 authority 状态」
还是「部署能力缺失」——两者的用户提示语义完全不同。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8001"
IDE_ACCEPT = "application/vnd.chipdesign.ide.v1+json"
SPACES = ["local/default/local", "local/default/peer-shared"]


def get(path: str, accept: str = "application/json") -> tuple[int, dict]:
    req = urllib.request.Request(f"{BASE}{path}", headers={"Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - 固定本机地址
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:160]}


def main() -> None:
    for space in SPACES:
        tenant, project, workspace = space.split("/")
        root = f"/api/v3/workspaces/{tenant}/{project}/{workspace}"
        status, listing = get(f"{root}/designs?limit=10")
        items = listing.get("items", []) if isinstance(listing, dict) else []
        print(f"== {space}: designs {status} count={len(items)}")
        for item in items:
            design_id = item["design_id"]
            detail_status, detail = get(f"{root}/designs/{design_id}")
            if detail_status != 200:
                print(f"   {item.get('design_key')} detail={detail_status}")
                continue
            authority = detail.get("draft_authority") if isinstance(detail, dict) else None
            src_code, src = get(f"{root}/designs/{design_id}/draft", IDE_ACCEPT)
            str_code, strc = get(f"{root}/designs/{design_id}/structure/draft", IDE_ACCEPT)
            print(
                f"   {item.get('design_key')} authority={authority} "
                f"source_draft={src_code}:{src.get('code', '')} "
                f"structure_draft={str_code}:{strc.get('code', '')}"
            )


if __name__ == "__main__":
    main()
