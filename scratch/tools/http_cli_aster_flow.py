"""One-shot real Verify flow for the registered Aster HTTP CLI provider."""

from __future__ import annotations

import inspect
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import Request, Response

from app.api.v3.deps import CONTEXT_ATTR, Identity
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import DraftPrecondition, RevisionCommitRequest
from app.api.v3.ide_provider_schemas import ProviderApproveRequest
from app.api.v3.ide_verification_schemas import (
    PlanFullInputRequest,
    VerificationPreviewRequest,
)
from app.api.v3.schemas import VerificationPlanCreateRequest
from app.api.v3.unified_runs import RunCreateRequest
from app.persistence.unified_backup import backup, verify_backup
from app.runtime.workspace import repository_root, scratch_root
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin, StageProvider, parse_plan_pin
from app.verification.registry import managed_visible_suite
from app.verification.task_models import VerificationPlanBody
from app.workflow.unified.models import StageKind
from app.models.rtl_bundle import text_bundle_digest
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from app.design.source_draft import SourceAsset, SourceDraft
from app.errors import ResourceNotFoundError


SCOPE = {"tenant": "local", "project": "default", "workspace": "dev"}
PROVIDER_ID = "verilator-http-cli-runner"


def _route(
    app,
    method: str,
    suffix: str,
    *,
    function_name: str | None = None,
    module_name: str | None = None,
):
    routes = list(app.routes)
    known_route_ids = {id(route) for route in routes}
    # IDE routes intentionally wrap the existing canonical URL dispatcher instead
    # of registering parallel URLs. Their APIRoutes live in the OpenAPI closure,
    # while app.routes exposes the legacy wrapper used for default JSON requests.
    openapi = getattr(app, "openapi", None)
    visited: set[int] = set()
    while callable(openapi) and id(openapi) not in visited:
        visited.add(id(openapi))
        try:
            closure = inspect.getclosurevars(openapi).nonlocals
        except (TypeError, ValueError):
            break
        modern_routes = closure.get("modern_routes")
        if isinstance(modern_routes, list):
            for route in modern_routes:
                if id(route) not in known_route_ids:
                    known_route_ids.add(id(route))
                    routes.append(route)
        previous = closure.get("previous_openapi")
        if not callable(previous):
            break
        openapi = previous

    matches = [route for route in routes
               if method in (getattr(route, "methods", None) or ()) and route.path.endswith(suffix)
               and (function_name is None or getattr(route.endpoint, "__name__", None) == function_name)
               and (module_name is None or getattr(route.endpoint, "__module__", None) == module_name)]
    if len(matches) != 1:
        choices = [
            f"{route.path}:{getattr(route.endpoint, '__module__', '?')}.{getattr(route.endpoint, '__name__', '?')}"
            for route in matches
        ]
        raise RuntimeError(
            f"expected one route for {method} {suffix}; found {len(matches)}: {choices}"
        )
    return matches[0]


def _checkpoint(stage: str, **details: object) -> None:
    """Persist a small diagnostic trail so long-running real runs remain observable."""
    path = Path(__file__).with_name("http_cli_aster_progress.jsonl")
    record = {"at": datetime.now(UTC).isoformat(), "stage": stage, **details}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")


def _invoke(app, route, *, params: dict[str, str], identity, context, payload=None,
            extra: dict[str, object] | None = None):
    path = route.path
    for name, value in params.items():
        path = path.replace("{" + name + "}", value)
    request = Request({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": next(iter(route.methods)), "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"", "headers": [],
        "client": ("127.0.0.1", 43123), "server": ("127.0.0.1", 8101),
        "path_params": params, "app": app,
    })
    response = Response()
    values: dict[str, object] = {
        **params, "request": request, "response": response,
        "identity": identity, "context": context,
    }
    if payload is not None:
        values["payload"] = payload
    if extra:
        values.update(extra)
    signature = inspect.signature(route.endpoint)
    kwargs = {key: value for key, value in values.items() if key in signature.parameters}
    return route.endpoint(**kwargs)


def _data(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    return value


def _summary(*, provider_version_id: str, design: dict, task: dict, old_plan: dict,
             new_plan: dict, pin: PlanInputPin, preflight: dict, run: dict,
             ledger: dict, backup_result: dict) -> dict:
    return {
        "provider": {"id": PROVIDER_ID, "version_id": provider_version_id,
                     "status": "active", "probe": "passed"},
        "design": {"id": design["design_id"], "name": design.get("display_name"),
                   "top": design.get("top_module"), "revision_id": pin.revision_id},
        "task": {"id": task["task_id"], "name": task.get("name")},
        "previous_plan": {"id": old_plan["plan_version_id"],
                          "version": old_plan["version"]},
        "plan": {"id": new_plan["plan_version_id"], "version": new_plan["version"],
                 "providers": [p.model_dump(mode="json") for p in pin.providers],
                 "expected_tests": pin.expected_tests,
                 "protected_digest": pin.protected_digest,
                 "assets": [a.path for a in pin.assets.files]},
        "preflight": preflight,
        "run": run,
        "execution_ledger": ledger,
        "backup": backup_result,
    }


def _verify_worker_provider_resolution(ctx: dict, *, scope: ResourceScope,
                                      provider_version_id: str) -> None:
    """Fail before Run submission if API and the actual Worker see different scopes/DBs."""
    worker = ctx["worker"]
    runtime_provider_service = worker._runtime._remote._providers
    worker_store = runtime_provider_service._store
    api_provider_route = _route(
        ctx["app"], "GET", "/eda-providers", module_name="app.api.v3.ide_providers",
    )
    api_provider_service = inspect.getclosurevars(api_provider_route.endpoint).nonlocals["providers"]
    api_store = api_provider_service._store
    project_scope = ResourceScope.project_scope(scope.tenant, scope.project)
    api_record = api_store.find_version(
        scope=project_scope, provider_version_id=provider_version_id,
    )
    worker_record = worker_store.find_version(
        scope=project_scope, provider_version_id=provider_version_id,
    )
    worker_scope = worker._scope

    def database_identity(store) -> dict[str, object]:
        settings = store._db.settings
        return {"profile": settings.profile.value, "database": settings.database,
                "host": settings.host, "port": settings.port}

    _checkpoint(
        "worker_provider_resolution",
        api_database=database_identity(api_store),
        worker_database=database_identity(worker_store),
        api_scope=project_scope.describe(),
        run_scope=scope.describe(),
        worker_scope=worker_scope.describe(),
        api_record_found=api_record is not None,
        worker_record_found=worker_record is not None,
        worker_record_scope=None if worker_record is None else worker_record.scope.describe(),
    )
    if worker_record is None:
        raise RuntimeError(
            "Worker cannot resolve the API-approved Provider version in the same project scope; "
            "refusing to submit a Run before fixing scope/database alignment"
        )
    # Exercise the same bindability path used by the Worker before allocating an attempt.
    runtime_provider_service.execution_context(
        scope=worker_scope, provider_version_id=provider_version_id,
        stage=StageKind.SIMULATION, now=datetime.now(UTC),
    )


def _submit_and_collect(*, ctx: dict, scope: ResourceScope, identity, context,
                        design: dict, task: dict, old_plan: dict, new_plan: dict,
                        next_pin: PlanInputPin, provider_version_id: str) -> int:
    """Submit one fresh Run from an already immutable, verified Plan input."""
    app = ctx["app"]
    design_id = str(design["design_id"])
    task_id = str(task["task_id"])
    params = {**SCOPE, "design_id": design_id}
    task_params = {**SCOPE, "task_id": task_id}
    preview = _data(_invoke(
        app, _route(app, "POST", "/verification-previews"), params=params,
        identity=identity, context=context,
        payload=VerificationPreviewRequest.model_validate({
            "schema": 1, "task_id": task_id,
            "plan_version_id": str(new_plan["plan_version_id"]),
            "design_revision_id": next_pin.revision_id,
        }),
    ))
    if preview.get("state") != "ready" or preview.get("blockers"):
        raise RuntimeError(f"Verify preflight blocked: {json.dumps(preview, ensure_ascii=False)}")
    _checkpoint("preflight_ready", preview_id=preview.get("preview_id"), state=preview.get("state"))

    submit_payload = RunCreateRequest.model_validate({
        "design_revision_id": next_pin.revision_id,
        "profile": new_plan["profile"], "profile_version": new_plan["profile_version"],
        "top_module": next_pin.top_module, "resources": next_pin.resources.model_dump(mode="json"),
        "accept_clamp": next_pin.accept_clamp, "verification_task_id": task_id,
        "verification_plan_version_id": str(new_plan["plan_version_id"]),
    })
    submitted = _data(_invoke(
        app, _route(app, "POST", "/designs/{design_id}/runs"), params=params,
        identity=identity, context=context, payload=submit_payload,
        extra={"key": f"aster-http-cli-run-{uuid4().hex}"},
    ))
    run = submitted["run"]
    run_id = str(run["run_id"])
    _checkpoint("run_submitted", run_id=run_id, created=submitted.get("created"))
    print(json.dumps({"event": "run_submitted", "run_id": run_id,
                      "created": submitted.get("created")}, ensure_ascii=False), flush=True)

    list_route = _route(app, "GET", "/runs", module_name="app.api.v3.unified_runs")
    deadline = time.monotonic() + 1800
    current = run
    while time.monotonic() < deadline:
        page = _data(_invoke(app, list_route, params=SCOPE, identity=identity, context=context,
                             extra={"scope": scope, "limit": 100, "design_id": design_id}))
        match = next((row for row in page.get("items", []) if row["run_id"] == run_id), None)
        if match is not None:
            current = match
        state = str(current.get("state", "")).upper()
        if state in {"PASSED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED"}:
            break
        time.sleep(3)
    else:
        raise TimeoutError(f"Run {run_id} did not reach a terminal state within 30 minutes")

    ledger = _data(_invoke(
        app, _route(app, "GET", "/execution-ledger"),
        params={**SCOPE, "run_id": run_id}, identity=identity, context=context,
        extra={"limit": 100},
    ))
    ledger_items = ledger.get("items", [])
    _checkpoint("run_terminal", run_id=run_id, state=current.get("state"),
                ledger_items=len(ledger_items))
    artifact_store = context.artifacts
    if not isinstance(artifact_store, ArtifactStore) or artifact_store.index is None or artifact_store.backend is None:
        raise RuntimeError("Unified artifact backup requires the configured MySQL index and MinIO backend")
    backup_dir = scratch_root() / "backups" / f"http-cli-aster-{run_id}"
    backup_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_summary = backup(context.database, artifact_store.index, artifact_store.backend, backup_dir)
    verified_backup = verify_backup(backup_dir, backup_summary.manifest_sha256)
    _checkpoint("backup_verified", run_id=run_id,
                manifest_sha256=backup_summary.manifest_sha256,
                object_count=verified_backup.object_count)
    result = _summary(
        provider_version_id=provider_version_id, design=design, task=task,
        old_plan=old_plan, new_plan=new_plan, pin=next_pin, preflight=preview,
        run={"id": run_id, "state": current.get("state"), "created": submitted.get("created")},
        ledger={"items": len(ledger_items), "records": ledger_items},
        backup_result={"path": str(backup_dir), "manifest_sha256": backup_summary.manifest_sha256,
                       "verified": verified_backup.manifest_sha256 == backup_summary.manifest_sha256,
                       "artifact_count": verified_backup.object_count,
                       "table_counts": verified_backup.counts},
    )
    out = Path("scratch/tools") / f"http_cli_aster_result-{run_id}.json"
    with out.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), flush=True)
    return 0 if str(current.get("state", "")).upper() == "PASSED" else 2


def _main(ctx: dict) -> int:
    _checkpoint("started")
    app = ctx["app"]
    context = getattr(app.state, CONTEXT_ATTR)
    local_access = app.state.local_access
    principal = context.authz.principal(
        local_access.subject, kind=PrincipalKind.USER, issuer="local",
        display_name="Local developer",
    )
    identity = Identity(principal=principal, via="local")
    scope = _workspace_scope(context, SCOPE["tenant"], SCOPE["project"], SCOPE["workspace"])

    providers_route = _route(
        app, "GET", "/eda-providers", module_name="app.api.v3.ide_providers",
    )
    provider_page = _data(_invoke(app, providers_route, params=SCOPE, identity=identity,
                                  context=context))
    provider_rows = provider_page["items"]
    provider = next((row for row in provider_rows if row["provider_id"] == PROVIDER_ID), None)
    if provider is None or provider.get("status") != "active":
        raise RuntimeError("HTTP CLI Provider is not active after its real connection probe")
    provider_version_id = provider["provider_version_id"]
    # Refresh the exact approved version through a real connection probe so its
    # durable capability snapshot includes the runner's explicit not_required
    # license fact. Probe success is only capability discovery, never a sim PASS.
    probe_start = _data(_invoke(
        app,
        _route(app, "POST", "/connection-tests",
               function_name="start_connection_test", module_name="app.api.v3.ide_providers"),
        params={**SCOPE, "provider_id": PROVIDER_ID}, identity=identity, context=context,
        extra={"provider_version_id": provider_version_id, "key": f"aster-probe-{uuid4().hex}"},
    ))
    probe_id = probe_start["probe_id"]
    probe_route = _route(
        app, "GET", "/connection-tests/{probe_id}",
        function_name="get_connection_test", module_name="app.api.v3.ide_providers",
    )
    probe = probe_start
    probe_deadline = time.monotonic() + 180
    while probe.get("state") == "running" and time.monotonic() < probe_deadline:
        time.sleep(1)
        probe = _data(_invoke(
            app, probe_route, params={**SCOPE, "provider_id": PROVIDER_ID,
                                     "probe_id": probe_id},
            identity=identity, context=context,
        ))
    if probe.get("state") != "passed":
        raise RuntimeError(f"HTTP CLI Provider connection probe did not pass: {probe}")
    _checkpoint("provider_probe_passed", provider_version_id=provider_version_id,
                probe_id=probe_id, license=probe.get("findings", {}).get("license"))
    approved = _data(_invoke(
        app,
        _route(app, "POST", "/approvals", function_name="approve_provider",
               module_name="app.api.v3.ide_providers"),
        params={**SCOPE, "provider_id": PROVIDER_ID}, identity=identity, context=context,
        payload=ProviderApproveRequest.model_validate({
            "provider_version_id": provider_version_id, "probe_id": probe_id,
        }),
    ))
    if approved.get("status") != "active":
        raise RuntimeError("HTTP CLI Provider did not remain active after its successful probe")
    if approved.get("license_state") != "not_required":
        raise RuntimeError("Approved HTTP CLI Provider did not persist license_state=not_required")
    _checkpoint("provider_ready", provider_version_id=provider_version_id,
                probe_id=probe_id, license_state=approved.get("license_state"))
    _verify_worker_provider_resolution(
        ctx, scope=scope, provider_version_id=provider_version_id,
    )
    preview_route = _route(
        app, "POST", "/verification-previews", function_name="create_preview",
        module_name="app.api.v3.ide_previews",
    )
    preflight_service = inspect.getclosurevars(preview_route.endpoint).nonlocals.get("preflight")
    if preflight_service is None or preflight_service._licenses is None:
        raise RuntimeError("Verify preflight did not receive the scoped Provider license resolver")
    resolved_license = preflight_service._licenses(scope, PROVIDER_ID, provider_version_id)
    resolver_store = inspect.getclosurevars(preflight_service._licenses).nonlocals.get(
        "eda_provider_store"
    )
    resolver_record = (None if resolver_store is None else resolver_store.find_version(
        scope=scope, provider_version_id=provider_version_id,
    ))
    _checkpoint("provider_license_resolved", provider_version_id=provider_version_id,
                resolved_license=resolved_license,
                resolved_record=None if resolver_record is None else {
                    "provider_id": resolver_record.provider_id,
                    "status": resolver_record.status.value,
                    "license_state": resolver_record.capabilities.get("license_state"),
                })
    if resolved_license != "not_required":
        raise RuntimeError(f"Scoped Provider license lookup returned {resolved_license!r}")

    designs = _data(_invoke(app, _route(
        app, "GET", "/designs", module_name="app.api.v3.designs",
    ), params=SCOPE,
                            identity=identity, context=context, extra={"limit": 100}))
    design = next((row for row in designs.get("items", [])
                   if row.get("top_module") == "aster_rv32im"
                   or "aster" in str(row.get("display_name", "")).lower()), None)
    if design is None:
        raise RuntimeError("No Aster RV32IM design found in local/default/dev")
    design_id = design["design_id"]
    _checkpoint("design_found", design_id=design_id, top_module=design.get("top_module"))
    params = {**SCOPE, "design_id": design_id}

    task_page = _data(_invoke(app, _route(app, "GET", "/designs/{design_id}/tasks"),
                              params=params, identity=identity, context=context,
                              extra={"limit": 100}))
    task = next((row for row in task_page.get("items", [])
                 if "aster" in str(row.get("name", "")).lower()), None)
    if task is None and len(task_page.get("items", [])) == 1:
        task = task_page["items"][0]
    if task is None:
        raise RuntimeError("Aster verification task not found")
    task_id = task["task_id"]
    _checkpoint("task_found", task_id=task_id)
    task_params = {**SCOPE, "task_id": task_id}

    plan_route = _route(app, "GET", "/tasks/{task_id}/plan-versions")
    plans = _data(_invoke(app, plan_route, params=task_params, identity=identity,
                          context=context, extra={"limit": 200})).get("items", [])
    if not plans:
        raise RuntimeError("Aster verification task has no plan versions")
    old_plan = max(plans, key=lambda row: int(row["version"]))
    old_plan_id = old_plan["plan_version_id"]
    _checkpoint("plan_found", plan_version_id=old_plan_id, version=old_plan["version"])

    # Read the checksum-verified stored JSON through the domain store, then parse and
    # normalize it into the current schema before appending a new immutable version.
    full_route = _route(
        app, "GET", "/tasks/{task_id}/plan-versions/{plan_version_id}/full-input",
        module_name="app.api.v3.ide_workflows",
    )
    workflows = inspect.getclosurevars(full_route.endpoint).nonlocals["workflows"]
    raw_binding = workflows._store.get_plan_binding(
        scope=scope, design_id=design_id, plan_version_id=old_plan_id,
    )
    if raw_binding is None:
        raise RuntimeError("Aster's latest plan has no registered full input")
    raw_spec = raw_binding["spec"]
    old_pin = parse_plan_pin(raw_spec)
    normalized = old_pin.payload()
    if text_bundle_digest(normalized) != old_pin.checksum:
        raise RuntimeError("Current Plan input cannot be normalized without changing its canonical digest")

    makefile, suite = managed_visible_suite("aster_rv32im", root=repository_root())
    required_assets = {suite.path, makefile}
    pinned_assets = {asset.path: asset for asset in old_pin.assets.files}
    if set(pinned_assets) != required_assets:
        raise RuntimeError(f"Aster Plan asset manifest differs from the registered suite: {sorted(pinned_assets)}")
    asset_bytes: dict[str, bytes] = {}
    for path, asset in pinned_assets.items():
        root = repository_root()
        source_path = (root / path).resolve()
        if not source_path.is_relative_to(root.resolve()) or not source_path.is_file() or source_path.is_symlink():
            raise RuntimeError(f"Registered Aster verification asset is missing or unsafe: {path}")
        raw = source_path.read_bytes()
        if len(raw) != asset.size_bytes:
            raise RuntimeError(f"Registered Aster verification asset size differs from Plan: {path}")
        from app.storage.artifact_store import sha256_of
        if sha256_of(raw) != asset.checksum:
            raise RuntimeError(f"Registered Aster verification asset checksum differs from Plan: {path}")
        asset_bytes[path] = raw
    _checkpoint("registered_assets_verified", paths=sorted(required_assets))

    old_resources = old_plan["resources"]
    existing_simulation = next(
        (item for item in old_pin.providers if item.stage is StageKind.SIMULATION), None,
    )
    reusable_plan = (
        existing_simulation is not None
        and existing_simulation.backend == "provider"
        and existing_simulation.provider_id == PROVIDER_ID
        and existing_simulation.provider_version_id == provider_version_id
        and int(old_resources.get("cpus", 0)) == 2
        and int(old_resources.get("memory_mib", 0)) == 3072
        and int(old_resources.get("timeout_s", 0)) >= 1800
    )
    if reusable_plan:
        _checkpoint("existing_plan_reused", plan_version_id=old_plan_id,
                    revision_id=old_pin.revision_id, resources=old_resources)
        return _submit_and_collect(
            ctx=ctx, scope=scope, identity=identity, context=context,
            design=design, task=task, old_plan=old_plan, new_plan=old_plan,
            next_pin=old_pin, provider_version_id=provider_version_id,
        )

    # Registry-owned tests must also be immutable revision inputs. Add the exact
    # registered bytes to a new revision while preserving the current RTL and history.
    source_route = _route(app, "GET", "/designs/{design_id}/draft", function_name="get_source")
    drafts = inspect.getclosurevars(source_route.endpoint).nonlocals["drafts"]
    try:
        source_state, source_doc = drafts.read(scope=scope, design_id=design_id, kind="source")
    except ResourceNotFoundError:
        # Older designs can have a valid legacy draft and immutable revision but no
        # independent asset-draft heads. Use the repository's explicit migration
        # service to adopt that exact draft without rewriting its content.
        legacy_draft = drafts.legacy.draft(scope=scope, design_id=design_id)
        if legacy_draft is None:
            raise RuntimeError("Aster has neither an asset draft nor an adoptable legacy draft")
        drafts.adopt_legacy(
            scope=scope, design_id=design_id, actor=identity.principal.subject,
            now=datetime.now(UTC), expected_version=legacy_draft.version,
            expected_checksum=legacy_draft.checksum,
        )
        source_state, source_doc = drafts.read(scope=scope, design_id=design_id, kind="source")
        _checkpoint("legacy_draft_adopted", source_version=source_state.version)
    if not isinstance(source_doc, SourceDraft):
        raise RuntimeError("Aster source draft is not an asset-backed source document")
    existing_assets = {asset.path: asset for asset in source_doc.assets}
    required_roles = {suite.path: "testbench", makefile: "verification_config"}
    additions = []
    for path in sorted(required_assets):
        expected = pinned_assets[path]
        existing = existing_assets.get(path)
        if existing is not None:
            if existing.checksum != expected.checksum or existing.size_bytes != expected.size_bytes:
                raise RuntimeError(f"Aster revision already contains a different asset at {path}")
            continue
        ref = context.artifacts.put_bytes(
            run_id=f"design-{design_id}",
            name=f"verification_asset_{expected.checksum.removeprefix('sha256:')}",
            data=asset_bytes[path], kind=ArtifactKind.TESTBENCH, filename=Path(path).name,
        )
        additions.append(SourceAsset(
            path=path, role=required_roles[path], checksum=expected.checksum,
            size_bytes=expected.size_bytes, artifact=ref,
        ))
    if additions:
        updated_source = SourceDraft.model_validate({
            **source_doc.payload(),
            "assets": [item.model_dump(mode="json") for item in (*source_doc.assets, *additions)],
        })
        source_state = drafts.save(
            scope=scope, document=updated_source, expected_version=source_state.version,
            expected_checksum=source_state.prepared.checksum,
            actor=identity.principal.subject, now=datetime.now(UTC),
        )
    structure_route = _route(app, "GET", "/designs/{design_id}/structure/draft",
                             function_name="get_structure")
    structure_drafts = inspect.getclosurevars(structure_route.endpoint).nonlocals["drafts"]
    structure_state, _structure_doc = structure_drafts.read(
        scope=scope, design_id=design_id, kind="structure",
    )
    commit_request = RevisionCommitRequest(
        source=DraftPrecondition(version=source_state.version, checksum=source_state.prepared.checksum),
        structure=DraftPrecondition(version=structure_state.version,
                                    checksum=structure_state.prepared.checksum),
        message="Pin registered Aster RV32IM Cocotb suite for Verify",
    )
    committed = _data(_invoke(
        app, _route(app, "POST", "/designs/{design_id}/revisions", function_name="commit"),
        params=params, identity=identity, context=context, payload=commit_request,
        extra={"key": f"aster-verification-assets-{uuid4().hex}"},
    ))
    revision_id = committed["revision"]["revision_id"]
    _checkpoint("verification_assets_revision_committed", revision_id=revision_id)

    # Preserve the exact revision, RTL, suite, and protected test checksums. Only pin
    # this new Plan version's simulation stage to the approved HTTP CLI provider.
    providers = [item for item in old_pin.providers if item.stage is not StageKind.SIMULATION]
    providers.append(StageProvider(
        stage=StageKind.SIMULATION, backend="provider", provider_id=PROVIDER_ID,
        provider_version_id=provider_version_id, recipe="default", max_attempts=1,
    ))
    next_pin_payload = {**normalized, "revision_id": revision_id,
                        "providers": [item.model_dump(mode="json") for item in providers],
                        "notes": "Aster RV32IM real Verilator run via HTTP CLI Provider"}

    old_resources = old_plan["resources"]
    # Keep the new plan immutable while reserving the full capacity of the local
    # development worker for this real Verilator run. The worker is configured
    # for 2 CPU / 3072 MiB; exceeding that would be clamped or rejected.
    plan_body = VerificationPlanBody(
        profile=old_plan["profile"], profile_version=old_plan["profile_version"],
        resources={
            **old_resources,
            "cpus": 2,
            "memory_mib": 3072,
            "timeout_s": max(old_resources["timeout_s"], 1800),
        },
        top_module=old_plan.get("top_module"), accept_clamp=old_plan["accept_clamp"],
    )
    next_pin_payload["resources"] = plan_body.resources.model_dump(mode="json")
    next_pin = PlanInputPin.model_validate(next_pin_payload)
    bound_provider = next((item for item in next_pin.providers
                           if item.stage is StageKind.SIMULATION), None)
    if (bound_provider is None or bound_provider.provider_id != PROVIDER_ID
            or bound_provider.provider_version_id != provider_version_id):
        raise RuntimeError("Aster Plan did not preserve the exact approved Provider version")
    create_payload = VerificationPlanCreateRequest.model_validate({
        **plan_body.payload(),
        "message": "真实 Verilator / Cocotb 验证：HTTP CLI Provider",
    })
    append_route = _route(app, "POST", "/tasks/{task_id}/plan-versions")
    created_plan = _data(_invoke(app, append_route, params=task_params, identity=identity,
                                 context=context, payload=create_payload,
                                 extra={"key": f"aster-http-cli-plan-{uuid4().hex}"}))
    new_plan = created_plan["plan"]
    new_plan_id = new_plan["plan_version_id"]

    pin_request = PlanFullInputRequest.model_validate({"schema": 2, "pin": next_pin.payload()})
    pin_route = _route(app, "PUT", "/tasks/{task_id}/plan-versions/{plan_version_id}/full-input")
    pinned = _data(_invoke(
        app, pin_route, params={**task_params, "plan_version_id": new_plan_id},
        identity=identity, context=context, payload=pin_request,
        extra={"key": f"aster-http-cli-pin-{uuid4().hex}"},
    ))
    if not pinned.get("created"):
        raise RuntimeError("Expected a newly pinned immutable full input")
    _checkpoint("plan_input_pinned", plan_version_id=new_plan_id, revision_id=revision_id)

    preview_request = VerificationPreviewRequest.model_validate({
        "schema": 1, "task_id": task_id, "plan_version_id": new_plan_id,
        "design_revision_id": next_pin.revision_id,
    })
    preview = _data(_invoke(
        app, _route(app, "POST", "/verification-previews"),
        params=params, identity=identity, context=context, payload=preview_request,
    ))
    if preview.get("state") != "ready" or preview.get("blockers"):
        raise RuntimeError(f"Verify preflight blocked: {json.dumps(preview, ensure_ascii=False)}")
    _checkpoint("preflight_ready", preview_id=preview.get("preview_id"), state=preview.get("state"))

    submit_payload = RunCreateRequest.model_validate({
        "design_revision_id": next_pin.revision_id,
        "profile": new_plan["profile"], "profile_version": new_plan["profile_version"],
        "top_module": next_pin.top_module, "resources": next_pin.resources.model_dump(mode="json"),
        "accept_clamp": next_pin.accept_clamp, "verification_task_id": task_id,
        "verification_plan_version_id": new_plan_id,
    })
    run_route = _route(app, "POST", "/designs/{design_id}/runs")
    submitted = _data(_invoke(
        app, run_route, params=params, identity=identity, context=context,
        payload=submit_payload, extra={"key": f"aster-http-cli-run-{uuid4().hex}"},
    ))
    run = submitted["run"]
    run_id = run["run_id"]
    _checkpoint("run_submitted", run_id=run_id, created=submitted.get("created"))
    print(json.dumps({"event": "run_submitted", "run_id": run_id,
                      "created": submitted.get("created")}, ensure_ascii=False), flush=True)

    list_route = _route(
        app, "GET", "/runs", module_name="app.api.v3.unified_runs"
    )
    deadline = time.monotonic() + 1800
    current = run
    while time.monotonic() < deadline:
        page = _data(_invoke(app, list_route, params=SCOPE, identity=identity, context=context,
                             extra={"scope": scope, "limit": 100, "design_id": design_id}))
        match = next((row for row in page.get("items", []) if row["run_id"] == run_id), None)
        if match is not None:
            current = match
        state = str(current.get("state", "")).upper()
        if state in {"PASSED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED"}:
            break
        time.sleep(3)
    else:
        raise TimeoutError(f"Run {run_id} did not reach a terminal state within 30 minutes")

    ledger_route = _route(app, "GET", "/execution-ledger")
    ledger = _data(_invoke(
        app, ledger_route, params={**SCOPE, "run_id": run_id}, identity=identity,
        context=context, extra={"limit": 100},
    ))
    ledger_items = ledger.get("items", [])
    _checkpoint("run_terminal", run_id=run_id, state=current.get("state"), ledger_items=len(ledger_items))

    # Capture an authoritative MySQL + MinIO snapshot and read it back through the
    # backup verifier. A unique directory avoids touching existing backups.
    artifact_store = context.artifacts
    if not isinstance(artifact_store, ArtifactStore) or artifact_store.index is None or artifact_store.backend is None:
        raise RuntimeError("Unified artifact backup requires the configured MySQL index and MinIO backend")
    backup_dir = scratch_root() / "backups" / f"http-cli-aster-{run_id}"
    backup_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_summary = backup(context.database, artifact_store.index, artifact_store.backend, backup_dir)
    verified_backup = verify_backup(backup_dir, backup_summary.manifest_sha256)
    _checkpoint("backup_verified", run_id=run_id, manifest_sha256=backup_summary.manifest_sha256,
                object_count=verified_backup.object_count)

    result = _summary(
        provider_version_id=provider_version_id, design=design, task=task,
        old_plan=old_plan, new_plan=new_plan, pin=next_pin, preflight=preview,
        run={"id": run_id, "state": current.get("state"), "created": submitted.get("created")},
        ledger={"items": len(ledger_items), "records": ledger_items},
        backup_result={"path": str(backup_dir), "manifest_sha256": backup_summary.manifest_sha256,
                       "verified": verified_backup.manifest_sha256 == backup_summary.manifest_sha256,
                       "artifact_count": verified_backup.object_count,
                       "table_counts": verified_backup.counts},
    )
    out = Path("scratch/tools/http_cli_aster_result.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
                   encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), flush=True)
    return 0 if str(current.get("state", "")).upper() == "PASSED" else 2


def main(ctx: dict) -> int:
    try:
        return _main(ctx)
    except BaseException as exc:  # noqa: BLE001 - keep failure details visible for diagnosis.
        _checkpoint("failed", error_type=type(exc).__name__, error=str(exc)[:500])
        raise
