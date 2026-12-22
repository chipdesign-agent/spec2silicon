"""Seed a counter in an explicitly selected isolated browser workspace.

Uses the same design ledger and artifact services as the browser seed. Existing
designs are never changed. Container credentials stay in memory and are not logged.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def container_info(name: str) -> dict:
    """Read a running, explicitly named isolated container without printing secrets."""
    if not re.fullmatch(r"cda-uni-(mysql|minio)-[0-9a-f]{12}", name):
        raise ValueError("Unexpected container name")
    result = subprocess.run(["docker", "inspect", name], check=True, capture_output=True, text=True)
    info = json.loads(result.stdout)[0]
    if not info["State"]["Running"]:
        raise ValueError("Selected container is not running")
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", required=True, type=Path)
    parser.add_argument("--reference-design", required=True, help="Existing design ID in the target workspace")
    parser.add_argument("--apply", action="store_true", help="Create the new design")
    args = parser.parse_args()
    if not args.apply:
        parser.error("--apply is required to write the design")
    path = args.instance.resolve()
    if path.parent.parent != ROOT / "scratch" or path.name != "instance.json":
        raise ValueError("Select a scratch instance.json")
    instance = json.loads(path.read_text(encoding="utf-8"))
    suffix = instance["suffix"]
    if (not re.fullmatch(r"[0-9a-f]{12}", suffix)
            or instance["scope"] != ["local", "default", "dev"]
            or instance["api"] != "http://127.0.0.1:8101"
            or instance["containers"] != {"mysql": f"cda-uni-mysql-{suffix}", "minio": f"cda-uni-minio-{suffix}"}
            or instance["schema"] != f"cda_unified_scratch_{suffix}"
            or instance["bucket"] != f"cda-unified-scratch-{suffix}"):
        raise ValueError("Instance does not match the requested browser workspace")
    mysql = container_info(instance["containers"]["mysql"])
    minio = container_info(instance["containers"]["minio"])
    mysql_env = dict(item.split("=", 1) for item in mysql["Config"]["Env"] if "=" in item)
    minio_env = dict(item.split("=", 1) for item in minio["Config"]["Env"] if "=" in item)
    sql_binding = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0]
    obj_binding = minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
    if sql_binding["HostIp"] != "127.0.0.1" or obj_binding["HostIp"] != "127.0.0.1":
        raise ValueError("Expected loopback bindings")

    from app.design.ledger import RevisionLedgerStore
    from app.design.ledger_service import RevisionLedgerService
    from app.design.models import DesignDraftBody, DesignRecord
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.space_store import SpaceAdminStore
    from app.storage.artifact_store import ArtifactStore
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

    profile = DatabaseProfile.SCRATCH
    cfg = dict(host="127.0.0.1", port=int(sql_binding["HostPort"]), user="root",
               password=mysql_env["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
    db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
    scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
    ledger = RevisionLedgerStore(db)
    # The design visible in the supplied screenshot must exist in this database.
    if not re.fullmatch(r"[0-9a-f]{32}", args.reference_design):
        raise ValueError("Invalid reference design ID")
    reference = ledger.get(scope=scope, design_id=args.reference_design)
    if reference is None or not reference.design_key.startswith("fifo-orfs-"):
        raise ValueError("Selected database does not contain the referenced FIFO design")
    key = "rtl-playground-counter"
    existing = ledger.get_by_key(scope=scope, design_key=key)
    if existing is not None:
        print(f"Existing design retained: {existing.design_id}")
        return 0
    index = MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile))
    remote = MinioArtifactBackend(MinioSettings(
        f"127.0.0.1:{obj_binding['HostPort']}", minio_env["MINIO_ROOT_USER"],
        minio_env["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile,
    ))
    artifacts = ArtifactStore(path.parent / "artifacts" / "cache", index=index, backend=remote)
    design_id = uuid4().hex
    source = (ROOT / "examples/playground/rtl/playground_counter.sv").read_text(encoding="utf-8")
    blocks = {}
    for i, name in enumerate(("clk", "rst", "en"), 1):
        blocks[f"b{i}"] = dict(id=f"b{i}", parent_id=None, name=name, kind="io", x=0, y=(i-1)*110,
                              width=1, io_direction="input", ports=[dict(id="p1", name=name, direction="output", width=1)], collapsed=False)
    blocks["b4"] = dict(id="b4", parent_id=None, name="counter", kind="counter", x=260, y=90,
                        width=8, ports=[dict(id=f"p{i}", name=n, direction=d, width=w) for i, n, d, w in
                                       ((1, "clk", "input", 1), (2, "rst", "input", 1), (3, "en", "input", 1), (4, "count", "output", 8))], collapsed=False)
    blocks["b5"] = dict(id="b5", parent_id=None, name="count", kind="io", x=540, y=90,
                        width=8, io_direction="output", ports=[dict(id="p1", name="count", direction="input", width=8)], collapsed=False)
    nets = {f"n{i}": dict(id=f"n{i}", scope_id=None, **{"from": {"block": f"b{i}", "port": "p1"},
              "to": {"block": "b4", "port": f"p{i}"}}) for i in range(1, 4)}
    nets["n4"] = {"id": "n4", "scope_id": None, "from": {"block": "b4", "port": "p4"}, "to": {"block": "b5", "port": "p1"}}
    diagram = dict(schema=2, design=key, blocks=blocks, nets=nets, block_order=list(blocks),
                   net_order=list(nets), cursor=dict(block=5, net=4))
    ports = [dict(name=n, direction="input", width=1) for n in ("clk", "rst", "en")]
    ports.append(dict(name="count", direction="output", width=8))
    body = DesignDraftBody.model_validate(dict(schema=3, design_id=design_id, top_module="playground_counter",
        entry_file="rtl/playground_counter.sv", files=[dict(path="rtl/playground_counter.sv", text=source)],
        parameters={"WIDTH": 8}, declared_ports=ports, diagram=diagram,
        design_configuration={"verification_package": "legacy"}))
    now = datetime.now(UTC)
    actor = "user:local-admin"  # Same local principal as the existing browser seed.
    record = DesignRecord(design_id, scope, key, "user", "active", "RTL Playground Counter",
                          "playground_counter", None, 0, 0, None, actor, now, now)
    design = ledger.create(record, draft=body)
    result = RevisionLedgerService(ledger, artifacts).commit(scope=scope, design=design, body=body,
        expected_draft_version=0, actor=actor, now=now, message="Initial counter playground")
    print(f"Created {design_id}, revision {result.revision.design_revision_id}")
    print(f"/workspaces/local/default/dev/designs/{design_id}/canvas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
