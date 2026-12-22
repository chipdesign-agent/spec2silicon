"""Launch a new, immutable Aquila ORFS run after the container RAM increase."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from inspect_aster_physical import ROOT, SpaceAdminStore, artifacts, db
from app.design.asset_revision_service import AssetRevisionService
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.persistence.orfs_run_store import OrfsRunStore
from app.security.auth_mode import AuthMode
from app.security.execution_authorization import ExecutionAuthorizationGate
from app.tools.eda.orfs_manager import OrfsRunManager, _default_runner_factory

WORKSPACE = "p-6b93fd734cd9e014"
DESIGN = "1a5c77364d5c409a9fdf7f60be817bd6"
PREVIOUS_RUN = "be79cb3faa3a492ea8fa443324f0fcdb"
REVISION = "71e6d911e2ca44a683baed9a6fc8420e"

scope = SpaceAdminStore(db).resolve_workspace("local", WORKSPACE, WORKSPACE)
store = OrfsRunStore(db)
runs = store.list_recent(scope=scope, design_id=DESIGN, limit=50)
if any(run.status in {"queued", "running"} for run in runs):
    raise RuntimeError("An Aquila ORFS run is already active; refusing to duplicate it")
previous = next(run for run in runs if run.run_id == PREVIOUS_RUN)
if previous.status != "failed" or previous.revision_id != REVISION or previous.top_module != "aquila_soc":
    raise RuntimeError("The expected memory-blocked Aquila run no longer matches the database")

snapshot = AssetRevisionService(db, artifacts).read(
    scope=scope, design_id=DESIGN, revision_id=REVISION
)
rtl_file = next(file for file in snapshot.source.files if file.path == "rtl/aquila_soc.sv")
rtl_source = artifacts.read_authoritative_bytes(rtl_file.artifact)
if rtl_file.file_digest != rtl_file.artifact.checksum:
    raise RuntimeError("Aquila RTL artifact checksum does not match its revision")

work_dir = ROOT / "scratch" / "aquila-1a5c7736-views" / "work"
os.environ.update(
    EDA_ISOLATION="docker",
    EDA_REQUIRE_DOCKER="1",
    EDA_DOCKER_IMAGE="cda-eda:phase12-orfs",
    EDA_DOCKER_CPUS="6",
    EDA_DOCKER_MEMORY="25088m",
    CDA_RESOURCE_PROFILE="large",
    CDA_WORK_DIR=str(work_dir),
)
manager = OrfsRunManager(
    store=store,
    artifacts=artifacts,
    runner_factory=_default_runner_factory(artifacts),
    autostart=False,
    max_inflight=1,
    events=EventStore(db),
    execution_gate=ExecutionAuthorizationGate(db, mode=AuthMode("local_token")),
)
run_id = uuid4().hex
manager.submit(
    scope=scope,
    run_id=run_id,
    design_id=DESIGN,
    revision_id=REVISION,
    rtl_path=rtl_file.path,
    requested_by=previous.requested_by,
    authorization=previous.params["authorization"],
    rtl_source=rtl_source,
    top="aquila_soc",
    platform="sky130hd",
    clock_port="clk",
    clock_period_ns=20,
    core_utilization=40,
    timeout_s=3600,
)
print(f"Started Aquila ORFS run {run_id} on revision {REVISION}", flush=True)
manager.drain()
result = store.get(scope=scope, run_id=run_id)
print(f"Final status: {result.status}; reason: {result.reason}", flush=True)
if result.report:
    print(f"Report status: {result.report.status}; artifacts: {len(result.report.artifacts)}", flush=True)
