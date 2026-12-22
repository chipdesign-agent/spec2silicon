"""Commit Aster to the explicitly selected isolated FIFO design, retaining its history."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402


def architecture(design_id: str):
    from app.design.structure import StructureDocument

    names = ("fetch", "decode", "execute", "memory", "writeback")
    blocks = {}
    for i, name in enumerate(names):
        ports = []
        if i:
            ports.append(dict(id="in", name="in_data", direction="input", width=32))
        if i < len(names) - 1:
            ports.append(dict(id="out", name="out_data", direction="output", width=32))
        blocks[f"b{i+1}"] = dict(id=f"b{i+1}", name=name, kind="logic" if i < 4 else "register",
            x=i*280, y=120, width=32, ports=ports,
            note="Conceptual pipeline stage. The authoritative implementation is in the RTL source.")
    blocks["b6"] = dict(id="b6", name="iterative_divider", kind="alu", x=560, y=390, width=32,
                        ports=[], note="Iterative divider instantiated by the execute stage in RTL.")
    blocks["b7"] = dict(id="b7", name="branch_predictor", kind="memory", x=0, y=390, width=32,
                        ports=[], note="Branch target table implemented inside the core RTL.")
    nets = {}
    for i in range(1, 5):
        nets[f"n{i}"] = dict(id=f"n{i}", scope_id=None,
            **{"from": {"block": f"b{i}", "port": "out"}, "to": {"block": f"b{i+1}", "port": "in"}})
    return StructureDocument.model_validate(dict(design_id=design_id, blocks=blocks, nets=nets,
        block_order=list(blocks), net_order=list(nets), cursor=dict(block=7, net=4)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--design-id")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = args.instance.resolve()
    if path.parent.parent != ROOT / "scratch" or path.name != "instance.json":
        raise ValueError("Expected a scratch instance.json")
    instance = json.loads(path.read_text(encoding="utf-8"))
    suffix = instance["suffix"]
    if (not re.fullmatch(r"[0-9a-f]{12}", suffix) or instance["scope"] != ["local", "default", "dev"]
        or instance["api"] != "http://127.0.0.1:8101"
        or instance["containers"] != {"mysql": f"cda-uni-mysql-{suffix}", "minio": f"cda-uni-minio-{suffix}"}
        or instance["schema"] != f"cda_unified_scratch_{suffix}"
        or instance["bucket"] != f"cda-unified-scratch-{suffix}"
        or (args.design_id is not None and not re.fullmatch(r"[0-9a-f]{32}", args.design_id))):
        raise ValueError("Unexpected isolated workspace identity")
    mysql = container_info(instance["containers"]["mysql"])
    minio = container_info(instance["containers"]["minio"])
    sql_env = dict(item.split("=", 1) for item in mysql["Config"]["Env"] if "=" in item)
    obj_env = dict(item.split("=", 1) for item in minio["Config"]["Env"] if "=" in item)
    sql = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0]
    obj = minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
    if sql["HostIp"] != "127.0.0.1" or obj["HostIp"] != "127.0.0.1":
        raise ValueError("Expected loopback bindings")

    from app.design.asset_service import DraftAssetService
    from app.design.asset_revision_service import AssetRevisionService
    from app.design.models import AssetDesignPatch
    from app.design.revision_assets import AssetCommitRequest
    from app.design.service import design_namespace
    from app.design.source_draft import SourceDraft, SourceFile
    from app.models.design_snapshot import DesignConfiguration, text_digest
    from app.models.enums import ArtifactKind
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.space_store import SpaceAdminStore
    from app.storage.artifact_store import ArtifactStore
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

    profile = DatabaseProfile.SCRATCH
    cfg = dict(host="127.0.0.1", port=int(sql["HostPort"]), user="root",
               password=sql_env["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
    db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
    scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
    backend = MinioArtifactBackend(MinioSettings(f"127.0.0.1:{obj['HostPort']}", obj_env["MINIO_ROOT_USER"],
        obj_env["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile))
    artifacts = ArtifactStore(path.parent / "artifacts" / "cache",
        index=MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile)), backend=backend)
    drafts = DraftAssetService(db, artifacts)
    if not args.design_id:
        if args.apply:
            parser.error("--design-id is required with --apply")
        from app.design.asset_store import DesignListQuery
        page = drafts.list_designs(scope=scope, query=DesignListQuery(query="fifo-orfs", status="active",
            category=None, tag=None, sort="created_at:desc", limit=100))
        for item in page.items:
            print(f"{item.design_id} {item.design_key} {item.display_name} top={item.top_module}")
        return 0
    design = drafts.view(scope=scope, design_id=args.design_id)
    print(f"Design {design.design_id}: {design.display_name}; top={design.top_module}; "
          f"key={design.design_key}; status={design.status}; head={design.head_revision_id}; authority={design.draft_authority}")
    if not design.design_key.startswith("fifo-orfs-") or design.status != "active":
        raise ValueError("Expected the active FIFO ORFS design")
    if not args.apply:
        return 0
    if design.top_module == "aster_rv32im":
        raise ValueError("Aster is already committed; no changes made")
    now = datetime.now(UTC)
    actor = "user:local-admin"
    if design.draft_authority == "legacy":
        old = drafts.legacy.draft(scope=scope, design_id=args.design_id)
        if old is None:
            raise ValueError("No legacy draft to preserve")
        drafts.adopt_legacy(scope=scope, design_id=args.design_id, actor=actor, now=now,
                            expected_version=old.version, expected_checksum=old.checksum)
    source_state, _ = drafts.read(scope=scope, design_id=args.design_id, kind="source")
    graph_state, _ = drafts.read(scope=scope, design_id=args.design_id, kind="structure")
    data = (ROOT / "examples/aster_rv32im/rtl/aster_rv32im.sv").read_bytes()
    digest = text_digest(data.decode("utf-8"))
    ref = artifacts.put_bytes(run_id=design_namespace(args.design_id), name=f"source_{digest[7:]}",
                              data=data, kind=ArtifactKind.RTL, filename="aster_rv32im.sv")
    file = SourceFile(path="rtl/aster_rv32im.sv", role="source", size_bytes=ref.size_bytes,
                      file_digest=ref.checksum, artifact=ref)
    source = SourceDraft(design_id=args.design_id, base_revision_id=design.head_revision_id,
        top_module="aster_rv32im", entry_file=file.path, files=(file,), compile_order=(file.path,),
        design_configuration=DesignConfiguration(verification_package="legacy"))
    graph = architecture(args.design_id)
    source_state = drafts.save(scope=scope, document=source, expected_version=source_state.version,
        expected_checksum=source_state.prepared.checksum, actor=actor, now=now)
    graph_state = drafts.save(scope=scope, document=graph, expected_version=graph_state.version,
        expected_checksum=graph_state.prepared.checksum, actor=actor, now=now)
    result = AssetRevisionService(db, artifacts).commit(scope=scope, design_id=args.design_id,
        request=AssetCommitRequest(source_version=source_state.version, source_checksum=source_state.prepared.checksum,
            structure_version=graph_state.version, structure_checksum=graph_state.prepared.checksum,
            message="Aster RV32IM educational CPU playground"), idempotency_key="aster-rv32im-playground-v1",
        actor=actor, now=now)
    design = drafts.view(scope=scope, design_id=args.design_id)
    drafts.patch(scope=scope, design_id=args.design_id,
        patch=AssetDesignPatch(display_name="Aster RV32IM", category="CPU",
            description="Educational five-stage RISC-V RV32IM core. ORFS physical results require a new run.",
            tags=("risc-v", "cpu", "playground")), expected_version=design.metadata_version,
        expected_checksum=design.checksum, actor=actor, now=now)
    print(f"Committed revision {result.revision.design_revision_id}; old revisions and runs retained.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
