"""Run one bounded ORFS job for the committed Aster playground in the isolated workspace."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402

DESIGN = "ebf47358efcb438687dc6ce68c1fe1ab"
REVISION = "72475d9279ff4e5a851ba25a229d1e87"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if not args.run:
        parser.error("--run is required to start the physical flow")
    path = args.instance.resolve()
    if path.parent.parent != ROOT / "scratch" or path.name != "instance.json":
        raise ValueError("Expected a scratch instance.json")
    instance = json.loads(path.read_text(encoding="utf-8"))
    suffix = instance["suffix"]
    if (instance["scope"] != ["local", "default", "dev"] or instance["api"] != "http://127.0.0.1:8101"
        or instance["containers"] != {"mysql": f"cda-uni-mysql-{suffix}", "minio": f"cda-uni-minio-{suffix}"}
        or instance["schema"] != f"cda_unified_scratch_{suffix}"
        or instance["bucket"] != f"cda-unified-scratch-{suffix}"):
        raise ValueError("Unexpected isolated workspace")
    mysql = container_info(instance["containers"]["mysql"])
    minio = container_info(instance["containers"]["minio"])
    sql_env = dict(item.split("=", 1) for item in mysql["Config"]["Env"] if "=" in item)
    obj_env = dict(item.split("=", 1) for item in minio["Config"]["Env"] if "=" in item)
    sql = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0]
    obj = minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
    if sql["HostIp"] != "127.0.0.1" or obj["HostIp"] != "127.0.0.1":
        raise ValueError("Expected loopback bindings")
    active = subprocess.run(["docker", "ps", "--filter", "label=cda.managed=1", "--format", "{{.Names}}"],
                            check=True, capture_output=True, text=True).stdout.splitlines()
    if active:
        raise ValueError("Managed EDA containers are already active")
    os.environ.update(EDA_ISOLATION="docker", EDA_DOCKER_IMAGE="cda-eda:phase12-demo",
                      EDA_DOCKER_CPUS="2", EDA_DOCKER_MEMORY="4096m", EDA_DOCKER_PIDS_LIMIT="512",
                      CDA_WORK_DIR=str(path.parent / "aster-orfs-work"))
    from app.design.asset_revision_service import AssetRevisionService
    from app.design.revision_assets import AssetRevisionSnapshot
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.orfs_run_store import OrfsRunStore
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.space_store import SpaceAdminStore
    from app.storage.artifact_store import ArtifactStore
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
    from app.tools.eda.orfs_manager import OrfsRunManager, _default_runner_factory

    profile = DatabaseProfile.SCRATCH
    cfg = dict(host="127.0.0.1", port=int(sql["HostPort"]), user="root",
               password=sql_env["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
    db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
    scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
    backend = MinioArtifactBackend(MinioSettings(f"127.0.0.1:{obj['HostPort']}", obj_env["MINIO_ROOT_USER"],
        obj_env["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile))
    artifacts = ArtifactStore(path.parent / "artifacts" / "cache",
        index=MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile)), backend=backend)
    snapshot = AssetRevisionService(db, artifacts).read(scope=scope, design_id=DESIGN, revision_id=REVISION)
    if not isinstance(snapshot, AssetRevisionSnapshot) or snapshot.source.top_module != "aster_rv32im":
        raise ValueError("Unexpected revision")
    file = next(item for item in snapshot.source.files if item.path == "rtl/aster_rv32im.sv")
    store = OrfsRunStore(db)
    recent = store.list_recent(scope=scope, limit=200)
    if any(run.status in ("pending", "running") for run in recent):
        raise ValueError("An ORFS job is already active")
    if any(run.revision_id == REVISION for run in recent):
        raise ValueError("A run for this revision already exists")
    manager = OrfsRunManager(store=store, artifacts=artifacts, runner_factory=_default_runner_factory(artifacts),
                             autostart=False, max_inflight=1)
    run_id = uuid4().hex
    manager.submit(scope=scope, run_id=run_id, design_id=DESIGN, revision_id=REVISION,
        rtl_path=file.path, requested_by="user:local-admin", rtl_source=artifacts.read_bytes(file.artifact),
        top="aster_rv32im", platform="sky130hd", clock_port="clk", clock_period_ns=100,
        core_utilization=30, timeout_s=1800)
    print(f"Started ORFS run {run_id}", flush=True)
    manager.drain()
    result = store.get(scope=scope, run_id=run_id)
    print(f"ORFS {run_id}: {result.status if result else 'missing'}; "
          f"{result.reason if result else ''}", flush=True)
    return 0 if result and result.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
