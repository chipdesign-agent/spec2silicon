"""Replace the active legacy canvas entry with a verified RISC-V source entry.

The original design, revisions, runs and object references are retained in the
archive. The new legacy draft is populated from the verified asset revision.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402

OLD_ID = "ebf47358efcb438687dc6ce68c1fe1ab"
OLD_HEAD = "72475d9279ff4e5a851ba25a229d1e87"
NEW_KEY = "aster-rv32im"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = args.instance.resolve()
    if path.parent.parent != ROOT / "scratch" or path.name != "instance.json":
        raise ValueError("Expected a scratch instance")
    instance = json.loads(path.read_text(encoding="utf-8"))
    suffix = instance["suffix"]
    if (not re.fullmatch(r"[0-9a-f]{12}", suffix)
            or instance["scope"] != ["local", "default", "dev"]
            or instance["api"] != "http://127.0.0.1:8101"
            or instance["containers"] != {"mysql": f"cda-uni-mysql-{suffix}", "minio": f"cda-uni-minio-{suffix}"}
            or instance["schema"] != f"cda_unified_scratch_{suffix}"
            or instance["bucket"] != f"cda-unified-scratch-{suffix}"):
        raise ValueError("Unexpected workspace identity")
    mysql = container_info(instance["containers"]["mysql"])
    minio = container_info(instance["containers"]["minio"])
    sql = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0]
    obj = minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
    if sql["HostIp"] != "127.0.0.1" or obj["HostIp"] != "127.0.0.1":
        raise ValueError("Expected loopback bindings")
    def env(info: dict) -> dict[str, str]:
        return dict(item.split("=", 1) for item in info["Config"]["Env"] if "=" in item)

    from app.design.asset_revision_service import AssetRevisionService
    from app.design.asset_service import DraftAssetService
    from app.design.ledger import RevisionLedgerStore
    from app.design.ledger_service import RevisionLedgerService
    from app.design.models import AssetDesignPatch, DesignDraftBody, DesignRecord
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.space_store import SpaceAdminStore
    from app.storage.artifact_store import ArtifactStore
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

    profile = DatabaseProfile.SCRATCH
    cfg = dict(host="127.0.0.1", port=int(sql["HostPort"]), user="root",
               password=env(mysql)["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
    db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
    scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
    backend = MinioArtifactBackend(MinioSettings(f"127.0.0.1:{obj['HostPort']}", env(minio)["MINIO_ROOT_USER"],
        env(minio)["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile))
    artifacts = ArtifactStore(path.parent / "artifacts" / "cache",
        index=MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile)), backend=backend)
    drafts = DraftAssetService(db, artifacts)
    old = drafts.view(scope=scope, design_id=OLD_ID)
    if old.head_revision_id != OLD_HEAD or old.top_module != "aster_rv32im":
        raise ValueError("Original design changed; refusing replacement")
    snapshot = AssetRevisionService(db, artifacts).read(scope=scope, design_id=OLD_ID, revision_id=OLD_HEAD)
    from app.design.revision_assets import execution_snapshot
    execution = execution_snapshot(drafts.documents, snapshot)
    if (execution.body.top_module != "aster_rv32im"
            or execution.body.entry_file != "rtl/aster_rv32im.sv"
            or len(execution.body.files) != 1):
        raise ValueError("Unexpected source snapshot")
    ledger = RevisionLedgerStore(db)
    existing = ledger.get_by_key(scope=scope, design_key=NEW_KEY)
    if existing is not None:
        state = ledger.draft(scope=scope, design_id=existing.design_id)
        if (state is None or state.body.top_module != "aster_rv32im"
                or state.body.files != execution.body.files or not existing.head_revision_id):
            raise ValueError("Replacement key is occupied by a different design")
        new_id = existing.design_id
    else:
        new_id = uuid4().hex
    print(f"Source {OLD_ID} at {OLD_HEAD}, replacement {NEW_KEY} ({new_id})", flush=True)
    if not args.apply:
        print("Read-only preflight. Use --apply to create and archive.")
        return 0
    now = datetime.now(UTC)
    actor = "user:local-admin"
    service = RevisionLedgerService(ledger, artifacts)
    if existing is None:
        body = DesignDraftBody.model_validate({
            **execution.body.payload(), "design_id": new_id, "base_revision_id": None,
        })
        record = DesignRecord(new_id, scope, NEW_KEY, "user", "active", "Aster RV32IM",
                              "aster_rv32im", None, 0, 0, None, actor, now, now)
        created = ledger.create(record, draft=body)
        result = service.commit(scope=scope, design=created, body=body, expected_draft_version=0,
                                actor=actor, now=now, message="RISC-V RV32IM canvas replacement")
        revision_id = result.revision.design_revision_id
    else:
        revision_id = existing.head_revision_id
    verified = service.read_revision(scope=scope, revision_id=revision_id)
    if verified.body.top_module != "aster_rv32im" or verified.body.files != execution.body.files:
        raise ValueError("Replacement verification failed; original retained")
    current = drafts.view(scope=scope, design_id=new_id)
    if current.metadata.category != "CPU":
        drafts.patch(scope=scope, design_id=new_id, patch=AssetDesignPatch(
            category="CPU", tags=("risc-v", "cpu", "playground"),
            description="Educational RV32IM core. Original physical runs remain on the archived design."),
            expected_version=current.metadata_version, expected_checksum=current.checksum, actor=actor, now=now)
    old = drafts.view(scope=scope, design_id=OLD_ID)
    if old.status != "archived":
        drafts.patch(scope=scope, design_id=OLD_ID, patch=AssetDesignPatch(
            display_name="Aster RV32IM (history)", status="archived"),
            expected_version=old.metadata_version, expected_checksum=old.checksum, actor=actor, now=now)
    print(f"Verified replacement {new_id}, revision {revision_id}; original archived.")
    print(f"/workspaces/local/default/dev/designs/{new_id}/canvas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
