"""Resume observation and evidence checks for the already-submitted Aster Run."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from app.api.v3.deps import CONTEXT_ATTR, Identity
from app.api.v3.designs import _workspace_scope
from app.persistence.unified_backup import backup, verify_backup
from app.runtime.workspace import scratch_root
from app.security.identity import PrincipalKind
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.results_xml import assess_results_bytes
from app.workflow.unified.models import RunState
from scratch.tools.http_cli_aster_flow import SCOPE, _checkpoint, _data, _invoke, _route


RUN_ID = "310439ddf4414909b5f95499585c6be7"
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED", "INTERRUPTED"}


def main(ctx: dict) -> int:
    app = ctx["app"]
    context = getattr(app.state, CONTEXT_ATTR)
    local_access = app.state.local_access
    principal = context.authz.principal(
        local_access.subject,
        kind=PrincipalKind.USER,
        issuer="local",
        display_name="Local developer",
    )
    identity = Identity(principal=principal, via="local")
    scope = _workspace_scope(context, SCOPE["tenant"], SCOPE["project"], SCOPE["workspace"])
    runs_route = _route(
        app, "GET", "/runs", module_name="app.api.v3.unified_runs",
    )
    deadline = time.monotonic() + 1800
    current: dict | None = None
    while time.monotonic() < deadline:
        page = _data(_invoke(
            app,
            runs_route,
            params=SCOPE,
            identity=identity,
            context=context,
            extra={"scope": scope, "limit": 100},
        ))
        current = next(
            (row for row in page.get("items", ()) if row.get("run_id") == RUN_ID),
            current,
        )
        if current is not None:
            state = str(current.get("state", "")).upper()
            _checkpoint("resume_run_observed", run_id=RUN_ID, state=state)
            print(json.dumps({"event": "run_state", "run_id": RUN_ID, "state": state}), flush=True)
            if state in TERMINAL:
                break
        time.sleep(3)
    else:
        raise TimeoutError(f"Run {RUN_ID} did not reach a terminal state within 30 minutes")

    if current is None:
        raise RuntimeError(f"Run {RUN_ID} is not visible in the unified Run list")

    ledger_route = _route(
        app,
        "GET",
        "/execution-ledger",
        module_name="app.api.v3.remote_execution_ledger",
    )
    ledger = _data(_invoke(
        app,
        ledger_route,
        params={**SCOPE, "run_id": RUN_ID},
        identity=identity,
        context=context,
        extra={"limit": 100},
    ))
    records = list(ledger.get("items", ()))

    evidence: dict[str, object] = {"state": current.get("state"), "ledger_records": records}
    manifest_ref = current.get("manifest")
    if manifest_ref is not None:
        version = int(manifest_ref["version"])
        manifest_route = _route(
            app,
            "GET",
            "/manifests/{version}",
            module_name="app.api.v3.unified_runs",
        )
        manifest_response = _invoke(
            app,
            manifest_route,
            params={**SCOPE, "run_id": RUN_ID, "version": str(version)},
            identity=identity,
            context=context,
            extra={"scope": scope},
        )
        manifest_bytes = manifest_response.body
        manifest_checksum = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
        if manifest_checksum != manifest_ref["checksum"]:
            raise RuntimeError("Published Run Manifest checksum does not match its Run reference")
        manifest = json.loads(manifest_bytes)
        evidence["manifest"] = {"version": version, "checksum": manifest_checksum}

        simulation = next(
            (stage for stage in manifest.get("stages", ())
             if stage.get("stage_id") == "simulation"),
            None,
        )
        publication = None if simulation is None else simulation.get("publication")
        simulation_evidence = None if publication is None else publication.get("simulation")
        result_ref = None if simulation_evidence is None else simulation_evidence.get("result")
        if result_ref is not None:
            artifact_route = _route(
                app,
                "GET",
                "/artifacts/{name}",
                module_name="app.api.v3.unified_runs",
            )
            response = _invoke(
                app,
                artifact_route,
                params={**SCOPE, "run_id": RUN_ID, "version": str(version),
                        "stage_id": "simulation", "name": result_ref["name"]},
                identity=identity,
                context=context,
                extra={"scope": scope},
            )
            xml_bytes = response.body
            xml_checksum = sha256_of(xml_bytes)
            if xml_checksum != result_ref["checksum"]:
                raise RuntimeError("Published results.xml checksum does not match its manifest reference")
            expected_tests = int(simulation_evidence["expected_tests"])
            assessment = assess_results_bytes(xml_bytes, expected_tests=expected_tests)
            evidence["results_xml"] = {
                "filename": result_ref["filename"],
                "checksum": xml_checksum,
                "bytes": len(xml_bytes),
                "expected_tests": expected_tests,
                "tests": assessment.counts.tests,
                "failures": assessment.counts.failures,
                "skipped": assessment.counts.skipped,
                "verdict": assessment.verdict.value,
            }
        else:
            evidence["results_xml"] = None
    else:
        evidence["manifest"] = None
        evidence["results_xml"] = None

    artifact_store = context.artifacts
    backup_result: dict[str, object] | None = None
    if (isinstance(artifact_store, ArtifactStore)
            and artifact_store.index is not None and artifact_store.backend is not None):
        backup_dir = scratch_root() / "backups" / (
            f"http-cli-aster-{RUN_ID}-lease-retry-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
        )
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        backup_summary = backup(
            context.database,
            artifact_store.index,
            artifact_store.backend,
            backup_dir,
        )
        verified = verify_backup(backup_dir, backup_summary.manifest_sha256)
        backup_result = {
            "path": str(backup_dir),
            "manifest_sha256": backup_summary.manifest_sha256,
            "verified": verified.manifest_sha256 == backup_summary.manifest_sha256,
            "artifact_count": verified.object_count,
            "table_counts": verified.counts,
        }
        evidence["backup"] = backup_result
        _checkpoint(
            "resume_backup_verified",
            run_id=RUN_ID,
            manifest_sha256=backup_summary.manifest_sha256,
            artifact_count=verified.object_count,
        )
    else:
        evidence["backup"] = {"verified": False, "reason": "MySQL/MinIO backup stores unavailable"}

    output = scratch_root() / "evidence" / f"http-cli-aster-{RUN_ID}-lease-retry.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2, sort_keys=True, default=str)
        stream.write("\n")
    print(json.dumps({
        "event": "run_evidence_complete",
        "run_id": RUN_ID,
        "state": current.get("state"),
        "ledger_records": len(records),
        "results_xml": evidence.get("results_xml"),
        "backup": backup_result,
        "evidence_path": str(output),
    }, ensure_ascii=False), flush=True)
    return 0 if current.get("state") == RunState.PASSED.value else 1
