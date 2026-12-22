import json

import pytest

from app.errors import ConfigurationError
from app.tools.eda.job_advanced import ARTIFACTS, SYNTHESIS_NETLIST_MAX_BYTES
from app.tools.eda.netlist_slice import gate_netlist_slice
from app.tools.eda.schematic import NETLIST_MAX_BYTES, measure_netlist


def test_archive_budget_is_independent_of_schematic_renderer():
    raw = b'{"modules":{"top":{"ports":{},"cells":{}}}}' + b" " * NETLIST_MAX_BYTES
    with pytest.raises(ConfigurationError, match="超过限额"):
        measure_netlist(raw)
    assert ARTIFACTS["synthesis"][1][-1] == SYNTHESIS_NETLIST_MAX_BYTES == 64 * 1024**2
    assert measure_netlist(raw, max_bytes=SYNTHESIS_NETLIST_MAX_BYTES) == (0, 0)


@pytest.mark.parametrize("flattened", [False, True])
def test_gate_slice_matches_native_bits_in_hierarchical_and_flattened_scopes(flattened):
    leaf = {"ports": {}, "cells": {
        "linked": {"type": "$_AND_", "connections": {"A": [5], "B": ["1"], "Y": [9]},
                   "port_directions": {"A": "input", "Y": "output"}},
        "unrelated": {"type": "$_OR_", "connections": {"A": [2], "Y": [8]}},
    }}
    if flattened:
        leaf["netnames"] = {"lane0.result": {"bits": [5, 7]}}
        leaf["cells"]["lane0"] = {"type": "$scopeinfo", "attributes": {"module_hdlname": "alu"}}
        modules = {"top": leaf}
    else:
        leaf["netnames"] = {"result": {"bits": [5, 7]}}
        modules = {"top": {"cells": {"lane0": {"type": "alu"}}}, "alu": leaf}
    raw = json.dumps({"modules": modules}).encode()
    result = gate_netlist_slice(raw, top="top", path=("lane0",), net="result", instance=None)
    assert (result.status, result.module, result.flattened, result.total) == ("ready", "alu", flattened, 1)
    assert result.rows[0].name == "linked"
    assert [pin.lanes for pin in result.rows[0].pins] == [(5,), ("1",), (9,)]
    assert gate_netlist_slice(raw, top="top", path=("lane_missing",), net=None, instance=None).status == "scope_missing"
    assert gate_netlist_slice(raw, top="top", path=("lane0",), net="removed", instance=None).status == "target_missing"


def test_gate_slice_bounds_cells_and_keeps_exact_selected_instance():
    cells = {str(i): {"type": "$_OR_", "connections": {"A": [2], "B": ["0"]}} for i in range(100)}
    raw = json.dumps({"modules": {"top": {"cells": cells}}}).encode()
    result = gate_netlist_slice(raw, top="top", path=(), net=None, instance="99")
    assert result.total == 100
    assert len(result.rows) == 64
    assert result.rows[0].name == "99"


def test_gate_slice_uses_scoped_netnames_when_flattening_removed_scope_markers():
    raw = json.dumps({"modules": {"top": {
        "ports": {},
        "netnames": {
            "u_cluster.g_core[0].u_core.debug_pc": {"bits": [11, 12, 13, 14]},
            "u_cluster.g_core[1].u_core.debug_pc": {"bits": [21, 22, 23, 24]},
        },
        "cells": {
            "core0_gate": {"type": "$_AND_", "connections": {"A": [11], "Y": [80]}},
            "core1_gate": {"type": "$_OR_", "connections": {"A": [21], "Y": [81]}},
            "other_gate": {"type": "$_OR_", "connections": {"A": [99], "Y": [100]}},
        },
    }}}).encode()
    result = gate_netlist_slice(raw, top="top", path=("u_cluster", "g_core[0].u_core"),
                                net="debug_pc", instance=None)
    assert result.status == "ready"
    assert result.module == "u_cluster.g_core[0].u_core"
    assert result.flattened is True
    assert [row.name for row in result.rows] == ["core0_gate"]
