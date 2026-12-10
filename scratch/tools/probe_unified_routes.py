"""只读：从 OpenAPI 路由表核对统一执行链是否真的装配（不需要凭据）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]

EXPECTED = (
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/overview",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/workflow-profiles",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/generate",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/runs",
    "/api/v3/workspaces/{tenant}/{project}/{workspace}/regression/batches",
)


def main() -> int:
    candidates = sorted(
        (ROOT / "scratch").glob("unified-live-*/instance.json"),
        key=lambda path: path.stat().st_mtime,
    )
    if not candidates:
        raise SystemExit("没有找到 instance.json")
    state = json.loads(candidates[-1].read_text(encoding="utf-8"))
    api = state["api"].rstrip("/")
    response = httpx.get(f"{api}/openapi.json", timeout=30.0)
    assert response.status_code == 200, (response.status_code, response.text[:200])
    paths = set(response.json().get("paths", {}))
    missing = [item for item in EXPECTED if item not in paths]
    unified = sorted(p for p in paths if "regression" in p or p.endswith("/overview"))
    print(json.dumps({
        "instance_suffix": state["suffix"],
        "total_routes": len(paths),
        "expected_present": len(EXPECTED) - len(missing),
        "expected_missing": missing,
        "overview_and_regression_routes": unified,
        "v2_routes": sorted(p for p in paths if p.startswith("/v2")),
        "status": "PASS" if not missing else "FAIL",
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
