"""登记 CDC/RDC 的网表格式与来源 fixture；非真实工具结论，定义后不执行。"""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cdc_rdc import ASYNC_ADAPTER, CdcRdcEvidence, check_cdc_rdc

PARAMETERS = {"DATA_WIDTH": 8, "DEPTH": 4}
DIGEST = "sha256:" + "a" * 64


def _netlist():
    ports = {name: {"direction": "input", "bits": [index + 1]}
             for index, name in enumerate(("wclk", "rclk", "wrst", "rrst"))}
    module = {"ports": ports, "netnames": {}, "cells": {}}
    for index, chain in enumerate(ASYNC_ADAPTER["chains"]):
        vectors = [[10 + index * 30 + vector * 3 + bit for bit in range(3)] for vector in range(4)]
        for key, bits in zip(("source", "stage1", "stage2"), vectors, strict=False):
            module["netnames"][chain[key]] = {"bits": bits}
        for label, data, output, clock, reset in (
            ("source", vectors[3], vectors[0], chain["source_clock"], chain["source_reset"]),
            ("first", vectors[0], vectors[1], chain["clock"], chain["reset"]),
            ("second", vectors[1], vectors[2], chain["clock"], chain["reset"]),
        ):
            module["cells"][f"{index}_{label}"] = {
                "type": "$adff", "parameters": {"CLK_POLARITY": "1", "ARST_POLARITY": "1", "ARST_VALUE": "000"},
                "port_directions": {"D": "input", "Q": "output", "CLK": "input", "ARST": "input"},
                "connections": {"D": data, "Q": output, "CLK": ports[clock]["bits"], "ARST": ports[reset]["bits"]},
            }
    return {"modules": {"async_fifo": module}}


def _check(store, netlist, *, command="yosys.synth", identity=DIGEST):
    net = store.put_json(run_id="yosys-fixture", name="netlist", payload=netlist, kind=ArtifactKind.BACKEND)
    execution = store.put_json(run_id="yosys-fixture", name="execution", payload=ExecutionResult(
        command_key=command, argv=("yosys", "synth.ys"), exit_code=0, duration_s=0,
    ).model_dump(mode="json"))
    report = store.put_json(run_id="run-fixture", name="synthesis", payload={
        "status": "OK", "top": "async_fifo", "verification_package": "enhanced-v1", "parameters": PARAMETERS,
        "bundle_digest": identity, "artifacts": {"netlist.json": net.model_dump(mode="json"),
        "execution": execution.model_dump(mode="json")},
    })
    return check_cdc_rdc(store, run_id="run-fixture", design="async_fifo", verification_package="enhanced-v1",
        parameters=PARAMETERS, bundle_digest=DIGEST, netlist=net, execution=execution, synthesis_report=report)


def test_connections_only_not_physical_signoff(tmp_path):
    result = _check(ArtifactStore(tmp_path / "artifacts"), _netlist())
    assert result.status == "CHECKED" and len(result.checks) == 2
    assert result.signoff is False and result.simulation_pass is False
    assert result.report is not None
    assert "亚稳态" in " ".join(result.limitations)
    with pytest.raises(ValidationError):
        CdcRdcEvidence.model_validate({**result.model_dump(), "adapter_digest": "sha256:" + "b" * 64})


@pytest.mark.parametrize("fault", ("clock", "reset", "data", "alias", "extra_driver"))
def test_names_do_not_prove_correct_connections(tmp_path, fault):
    netlist = deepcopy(_netlist())
    module = netlist["modules"]["async_fifo"]
    cell = module["cells"]["0_second"]
    if fault == "clock":
        cell["connections"]["CLK"] = module["ports"]["rclk"]["bits"]
    elif fault == "reset":
        cell["connections"]["ARST"] = module["ports"]["rrst"]["bits"]
    elif fault == "data":
        cell["connections"]["D"] = module["netnames"]["read_gray"]["bits"]
    elif fault == "alias":
        module["netnames"]["read_sync2"]["bits"] = module["netnames"]["read_sync1"]["bits"]
    else:
        module["cells"]["extra"] = deepcopy(cell)
    result = _check(ArtifactStore(tmp_path / "artifacts"), netlist)
    assert result.status == "FAILED"


@pytest.mark.parametrize("fault", ("cell", "malformed", "command", "identity"))
def test_unsupported_never_becomes_checked(tmp_path, fault):
    netlist = _netlist()
    if fault == "cell":
        netlist["modules"]["async_fifo"]["cells"]["0_second"]["type"] = "$vendor_cell"
    if fault == "malformed":
        netlist = {"modules": []}
    result = _check(ArtifactStore(tmp_path / "artifacts"), netlist,
        command="fixture" if fault == "command" else "yosys.synth",
        identity="sha256:" + "b" * 64 if fault == "identity" else DIGEST)
    assert result.status == "UNSUPPORTED" and not result.checks


def test_missing_netlist_remains_not_run(tmp_path):
    result = check_cdc_rdc(ArtifactStore(tmp_path / "artifacts"), run_id="fixture", design="async_fifo",
        verification_package="enhanced-v1", parameters=PARAMETERS, bundle_digest=DIGEST,
        netlist=None, execution=None)
    assert result.status == "not_run" and not result.checks
