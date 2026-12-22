"""One-shot local driver for validating the registered HTTP CLI Provider."""

from __future__ import annotations

import json
import time
from pathlib import Path
from uuid import uuid4

from fastapi import Request, Response

from app.api.v3.deps import CONTEXT_ATTR, Identity
from app.api.v3.ide_provider_schemas import ProviderApproveRequest
from app.security.identity import PrincipalKind


SCOPE = {"tenant": "local", "project": "default", "workspace": "dev"}
PROVIDER_ID = "verilator-http-cli-runner"


def _route(app, method: str, suffix: str):
    for route in app.routes:
        if method in (getattr(route, "methods", None) or ()) and route.path.endswith(suffix):
            return route
    raise RuntimeError(f"registered route not found: {method} {suffix}")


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
    values: dict[str, object] = {**params, "request": request, "response": response,
                                 "identity": identity, "context": context}
    if payload is not None:
        values["payload"] = payload
    if extra:
        values.update(extra)
    import inspect
    signature = inspect.signature(route.endpoint)
    kwargs = {key: value for key, value in values.items() if key in signature.parameters}
    return route.endpoint(**kwargs)


def _data(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, dict):
        return value
    return value


def main(ctx: dict) -> int:
    app = ctx["app"]
    context = getattr(app.state, CONTEXT_ATTR)
    local_access = app.state.local_access
    principal = context.authz.principal(
        local_access.subject, kind=PrincipalKind.USER, issuer="local",
        display_name="Local developer",
    )
    identity = Identity(principal=principal, via="local")

    providers_route = _route(app, "GET", "/eda-providers")
    provider_page = _data(_invoke(app, providers_route, params=SCOPE, identity=identity,
                                  context=context))
    provider_rows = provider_page["items"]
    provider = next((row for row in provider_rows if row["provider_id"] == PROVIDER_ID), None)
    if provider is None:
        raise RuntimeError("HTTP CLI Provider was not registered in this workspace")
    version_id = provider["provider_version_id"]
    provider_path = "/eda-providers/{provider_id}"
    if provider["status"] != "active":
        start_route = _route(app, "POST", "/eda-providers/{provider_id}/connection-tests")
        probe = _data(_invoke(
            app, start_route, params={**SCOPE, "provider_id": PROVIDER_ID},
            identity=identity, context=context,
            extra={"provider_version_id": version_id, "key": f"aster-cli-probe-{uuid4().hex}"},
        ))
        probe_id = probe["probe_id"]
        probe_route = _route(app, "GET", "/eda-providers/{provider_id}/connection-tests/{probe_id}")
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            probe = _data(_invoke(
                app, probe_route,
                params={**SCOPE, "provider_id": PROVIDER_ID, "probe_id": probe_id},
                identity=identity, context=context,
            ))
            if probe["state"] != "running":
                break
            time.sleep(0.5)
        if probe["state"] != "passed":
            raise RuntimeError(f"HTTP CLI Provider probe {probe['state']}: {probe.get('detail', '')}")
        approve_route = _route(app, "POST", "/eda-providers/{provider_id}/approvals")
        _invoke(
            app, approve_route, params={**SCOPE, "provider_id": PROVIDER_ID},
            identity=identity, context=context,
            payload=ProviderApproveRequest.model_validate({
                "schema": 1, "provider_version_id": version_id, "probe_id": probe_id,
            }),
        )

    designs_route = _route(app, "GET", "/designs")
    designs = _data(_invoke(app, designs_route, params=SCOPE, identity=identity, context=context,
                            extra={"limit": 100}))
    design_rows = designs.get("items", [])
    design = next((row for row in design_rows
                   if row.get("top_module") == "aster_rv32im"
                   or "aster" in str(row.get("display_name", "")).lower()), None)
    if design is None:
        raise RuntimeError("No Aster RV32IM design found in local/default/dev")
    design_id = design["design_id"]

    task_route = _route(app, "GET", "/designs/{design_id}/tasks")
    task_page = _data(_invoke(
        app, task_route, params={**SCOPE, "design_id": design_id},
        identity=identity, context=context, extra={"limit": 100},
    ))
    task_rows = task_page.get("items", [])
    task = next((row for row in task_rows if "aster" in str(row.get("name", "")).lower()), None)
    if task is None and len(task_rows) == 1:
        task = task_rows[0]
    if task is None:
        raise RuntimeError(f"Aster verification task not found; task_count={len(task_rows)}")
    task_id = task["task_id"]

    plan_route = _route(app, "GET", "/tasks/{task_id}/plan-versions")
    plan_page = _data(_invoke(
        app, plan_route, params={**SCOPE, "task_id": task_id}, identity=identity,
        context=context, extra={"limit": 200},
    ))
    plans = plan_page.get("items", [])
    if not plans:
        raise RuntimeError("Aster verification task has no plan versions")
    plan = max(plans, key=lambda row: int(row["version"]))
    full_route = _route(app, "GET", "/tasks/{task_id}/plan-versions/{plan_version_id}/full-input")
    full_input = _data(_invoke(
        app, full_route, params={**SCOPE, "task_id": task_id,
                                 "plan_version_id": plan["plan_version_id"]},
        identity=identity, context=context,
    ))
    pin = full_input["pin"]

    findings = {
        "provider_id": PROVIDER_ID,
        "provider_version_id": version_id,
        "provider_status": "active",
        "design": {"design_id": design_id, "display_name": design.get("display_name"),
                   "top_module": design.get("top_module")},
        "task": {"task_id": task_id, "name": task.get("name")},
        "plan": {"plan_version_id": plan["plan_version_id"], "version": plan["version"],
                 "profile": plan["profile"], "profile_version": plan["profile_version"],
                 "top_module": plan.get("top_module")},
        "full_input": {
            "schema": full_input["schema"],
            "providers": pin.get("providers", []),
            "assets": {
                "expected_tests": pin.get("assets", {}).get("expected_tests"),
                "entry_file": pin.get("assets", {}).get("entry_file"),
                "files": [item.get("path") for item in pin.get("assets", {}).get("files", [])],
            },
            "workflow_version_id": pin.get("workflow_version_id"),
            "simulator_profile_version_id": pin.get("simulator_profile_version_id"),
            "revision_id": pin.get("revision_id"),
        },
    }
    output = Path("scratch/tools/http_cli_runner_inspection.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(findings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(findings, ensure_ascii=False, sort_keys=True))
    return 0
