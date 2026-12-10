"""生成旧 v2 退役的只读审计基线；不写数据库、不启动执行器、不回显凭据。"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v2.service import ArchivedV2Read
from app.api.v3.app import create_v3_app
from app.api.v3.deps import CONTEXT_ATTR
from app.api.v3.serve import load_service_environment
from app.persistence.run_store import ArchivedV2RunStore
from app.security.scope import ResourceScope

OUTPUT = ROOT / "scratch" / "v2-retirement-baseline.json"
V2_PREFIXES = ("app.api.v2", "app.workflow.v2")
SCAN_ROOTS = (ROOT / "app", ROOT / "tests", ROOT / "scripts", ROOT / "scratch" / "tools")
TEXT_SUFFIXES = {".py", ".md", ".json", ".toml", ".yml", ".yaml", ".sh", ".ps1", ".ts", ".tsx"}
SKIP_DIRS = {
    ".git", ".pytest_cache", ".ruff_cache", ".qoder", "__pycache__", "node_modules", "dist", "build",
    "artifacts", "runs", "out", "scratch",
}


def _walk_files(root: Path) -> list[Path]:
    """剪枝遍历；避免在 WSL drvfs 上进入历史产物目录。"""
    files: list[Path] = []
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        base = Path(directory)
        files.extend(base / name for name in sorted(filenames))
    return files


def _git(*args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
    )
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def _sha256(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _route_decorators(path: Path) -> list[dict[str, Any]]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    routes: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            method = decorator.func.attr.upper()
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"} or not decorator.args:
                continue
            target = decorator.args[0]
            if isinstance(target, ast.Constant) and isinstance(target.value, str):
                routes.append({
                    "file": path.relative_to(ROOT).as_posix(),
                    "line": node.lineno,
                    "method": method,
                    "path": target.value,
                    "function": node.name,
                })
    return sorted(routes, key=lambda item: (item["path"], item["method"], item["line"]))


def _import_graph() -> dict[str, Any]:
    imports: list[dict[str, Any]] = []
    files = 0
    for scan_root in SCAN_ROOTS:
        if not scan_root.exists():
            continue
        for path in _walk_files(scan_root):
            if path.suffix != ".py":
                continue
            files += 1
            try:
                tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            except (OSError, UnicodeDecodeError, SyntaxError):
                continue
            for node in ast.walk(tree):
                modules: list[tuple[str, list[str], int]] = []
                if isinstance(node, ast.Import):
                    modules = [(alias.name, [alias.asname or alias.name.split(".")[-1]], node.lineno)
                               for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [(node.module, [alias.name for alias in node.names], node.lineno)]
                for module, names, line in modules:
                    if module.startswith(V2_PREFIXES):
                        imports.append({
                            "file": path.relative_to(ROOT).as_posix(),
                            "line": line,
                            "module": module,
                            "names": names,
                        })
    return {
        "python_files_scanned": files,
        "v2_import_count": len(imports),
        "imports": sorted(imports, key=lambda item: (item["file"], item["line"], item["module"])),
    }


def _frontend_routes() -> list[dict[str, Any]]:
    path = ROOT / "web" / "src" / "App.tsx"
    text = path.read_text(encoding="utf-8-sig")
    routes: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if "<Route" not in line:
            continue
        match = re.search(r'\bpath="([^"]+)"', line)
        if match:
            routes.append({"line": line_number, "path": match.group(1)})
    return routes


def _compose_topology() -> dict[str, Any]:
    path = ROOT / "docker" / "app.compose.yml"
    text = path.read_text(encoding="utf-8-sig")
    try:
        import yaml
    except ImportError:
        return {"file": path.relative_to(ROOT).as_posix(), "parser": "unavailable", "services": {}}
    payload = yaml.safe_load(text) or {}
    services: dict[str, Any] = {}
    for name, config in (payload.get("services") or {}).items():
        environment = config.get("environment") or {}
        if isinstance(environment, dict):
            environment_keys = sorted(str(key) for key in environment)
        else:
            environment_keys = sorted(str(item).split("=", 1)[0] for item in environment)
        services[str(name)] = {
            "image": config.get("image"),
            "profiles": config.get("profiles", []),
            "command": config.get("command"),
            "ports": config.get("ports", []),
            "volumes": config.get("volumes", []),
            "environment_keys": environment_keys,
        }
    return {"file": path.relative_to(ROOT).as_posix(), "parser": "yaml", "services": services}


def _external_consumers() -> dict[str, Any]:
    references: list[dict[str, Any]] = []
    patterns = (re.compile(r"/v2/"), re.compile(r"app\.api\.v2"), re.compile(r"app\.workflow\.v2"))
    for path in _walk_files(ROOT):
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for line_number, line in enumerate(lines, start=1):
            if any(pattern.search(line) for pattern in patterns):
                references.append({
                    "file": path.relative_to(ROOT).as_posix(),
                    "line": line_number,
                })
    return {
        "reference_count": len(references),
        "references": sorted(references, key=lambda item: (item["file"], item["line"])),
        "note": "只记录路径与行号，不回显可能包含配置值的原文；未知消费者按仍在使用处理。",
    }


def _table_presence(database: Any, tables: tuple[str, ...]) -> dict[str, bool]:
    markers = ",".join("%s" for _ in tables)
    with database.connection() as conn:
        rows = database.fetch_all(
            conn,
            "SELECT table_name AS table_name FROM information_schema.tables "
            f"WHERE table_schema = DATABASE() AND table_name IN ({markers})",
            tables,
        )
    present = {str(row["table_name"]) for row in rows}
    return {table: table in present for table in tables}


def _history_baseline(app: Any) -> dict[str, Any]:
    context = getattr(app.state, CONTEXT_ATTR, None)
    if context is None:
        return {"available": False, "reason": "v3 context 未装配"}
    database = context.database
    archives = ArchivedV2RunStore(database)
    reader = ArchivedV2Read(context.artifacts)
    required_tables = (
        "platform_runs", "platform_legacy_runs", "platform_unified_runs",
        "platform_unified_revisions", "platform_unified_run_stages",
    )
    result: dict[str, Any] = {
        "available": False,
        "required_tables": _table_presence(database, required_tables),
        "samples": [],
    }
    with database.connection() as conn:
        rows = database.fetch_all(
            conn,
            "SELECT legacy_run_id,tenant_id,project_id,workspace_id,owner_subject "
            "FROM platform_legacy_runs ORDER BY mapped_at DESC LIMIT 50",
        )
    for row in rows:
        try:
            scope = ResourceScope.workspace_scope(
                str(row["tenant_id"]), str(row["project_id"]),
                str(row["workspace_id"]), str(row["owner_subject"]),
            )
            archive = archives.get(scope=scope, run_id=str(row["legacy_run_id"]))
            if archive is None:
                continue
            evidence = reader.evidence(archive)
            if evidence is None:
                continue
            public_refs = evidence.public_refs()
            sample: dict[str, Any] = {
                "run_id": archive.record.run_id,
                "design": archive.record.design,
                "classification": archive.classification,
                "scope": scope.describe(),
                "report": {
                    "name": evidence.ref.name,
                    "version": evidence.ref.version,
                    "size_bytes": len(evidence.raw),
                    "sha256": _sha256(evidence.raw),
                },
                "public_artifacts": [
                    {
                        "name": ref.name,
                        "version": ref.version,
                        "size_bytes": ref.size_bytes,
                        "checksum": ref.checksum,
                        "kind": ref.kind.value,
                        "media_type": ref.media_type,
                    }
                    for ref in public_refs
                ],
                "verified_artifact_bytes": [],
            }
            for ref in [item for item in public_refs if item != evidence.ref][:3]:
                raw = reader.read(ref)
                sample["verified_artifact_bytes"].append({
                    "name": ref.name,
                    "version": ref.version,
                    "size_bytes": len(raw),
                    "sha256": _sha256(raw),
                })
            try:
                zip_ref, zip_raw, package = reader.export(archive, version=None)
                sample["export"] = {
                    "name": zip_ref.name,
                    "version": zip_ref.version,
                    "size_bytes": len(zip_raw),
                    "sha256": _sha256(zip_raw),
                    "package": package,
                }
            except Exception as exc:  # noqa: BLE001 - 基线必须记录真实不可用原因
                sample["export"] = {"available": False, "error_type": type(exc).__name__}
            result["samples"].append(sample)
            result["available"] = True
            break
        except Exception as exc:  # noqa: BLE001 - 单个坏样本不能隐藏其它候选
            result["samples"].append({
                "legacy_run_id": str(row["legacy_run_id"]),
                "available": False,
                "error_type": type(exc).__name__,
            })
    if not result["available"]:
        result["reason"] = "没有同时具备显式 scope、有效报告和可读 Artifact 的历史样本"
    return result


def main() -> int:
    if OUTPUT.exists():
        print(f"拒绝覆盖已有基线文件：{OUTPUT}", file=sys.stderr)
        return 2
    load_service_environment()
    v3_app = create_v3_app()
    context = getattr(v3_app.state, CONTEXT_ATTR, None)
    if context is None:
        print("v3 上下文未装配，无法生成基线", file=sys.stderr)
        return 2
    v3_routes = sorted(
        (
            {"path": route.path, "methods": sorted(getattr(route, "methods", []) or [])}
            for route in v3_app.routes if hasattr(route, "path")
        ),
        key=lambda item: (item["path"], item["methods"]),
    )
    untracked = [
        line[3:] for line in _git("status", "--porcelain", "--untracked-files=all").splitlines()
        if line.startswith("?? ")
    ]
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "git": {
            "head": _git("rev-parse", "HEAD"),
            "branch": _git("branch", "--show-current"),
            "untracked_files": untracked,
        },
        "v2_routes": {
            "standalone": _route_decorators(ROOT / "app" / "api" / "v2" / "app.py"),
            "unified_compat": _route_decorators(ROOT / "app" / "api" / "v2" / "unified.py"),
        },
        "v3_routes": v3_routes,
        "frontend_routes": _frontend_routes(),
        "compose": _compose_topology(),
        "imports": _import_graph(),
        "external_consumers": _external_consumers(),
        "compatibility": {
            "v3_app_constructed": True,
            "auth_mode": context.settings.auth_mode.value,
            "storage": context.artifacts.storage_summary(),
            "unified_enabled": context.settings.unified_scratch_image_id is not None,
            "legacy_api_enabled": context.settings.legacy_api,
        },
        "history": _history_baseline(v3_app),
        "safety": {
            "database_written": False,
            "executor_started": False,
            "credentials_recorded": False,
            "historical_bytes_rewritten": False,
        },
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(OUTPUT.relative_to(ROOT)),
        "sha256": _sha256(OUTPUT.read_bytes()),
        "v2_route_count": len(payload["v2_routes"]["standalone"]) + len(payload["v2_routes"]["unified_compat"]),
        "v3_route_count": len(v3_routes),
        "frontend_route_count": len(payload["frontend_routes"]),
        "v2_import_count": payload["imports"]["v2_import_count"],
        "external_reference_count": payload["external_consumers"]["reference_count"],
        "history_available": payload["history"]["available"],
        "unified_enabled": payload["compatibility"]["unified_enabled"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
