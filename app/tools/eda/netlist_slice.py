"""Read a bounded gate neighborhood from a published Yosys netlist."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from app.tools.eda.job_advanced import SYNTHESIS_NETLIST_MAX_BYTES

MAX_CELLS = 64
MAX_PINS = 32
Bit = int | Literal["0", "1", "x", "z"]


class GatePin(BaseModel):
    pin: str
    direction: Literal["input", "output", "inout", "—"]
    width: int = Field(ge=0)
    lanes: tuple[Bit, ...] = Field(max_length=32)


class GateCell(BaseModel):
    name: str
    type: str
    pin_count: int = Field(ge=0)
    pins: tuple[GatePin, ...] = Field(max_length=MAX_PINS)


class GateNetlistSlice(BaseModel):
    status: Literal["ready", "scope_missing", "target_missing"] = "ready"
    module: str | None = None
    flattened: bool = False
    total: int = Field(default=0, ge=0)
    rows: tuple[GateCell, ...] = Field(default=(), max_length=MAX_CELLS)


def gate_netlist_slice(raw: bytes, *, top: str, path: tuple[str, ...], instance: str | None,
                       net: str | None) -> GateNetlistSlice:
    if not 0 < len(raw) <= SYNTHESIS_NETLIST_MAX_BYTES:
        raise ValueError("netlist exceeds the archive budget")
    modules = json.loads(raw)["modules"]
    if top not in modules:
        raise ValueError("netlist is missing the registered top")
    module_name, module = top, modules[top]
    prefix = ""
    for index, part in enumerate(path):
        cells = module["cells"]
        cell = cells.get(part)
        if cell is not None and cell["type"] in modules:
            module_name = cell["type"]
            module = modules[module_name]
            continue
        scope_name = ".".join(path[index:])
        marker = cells.get(scope_name)
        if marker is not None and marker["type"] == "$scopeinfo":
            module_name = marker.get("attributes", {}).get("module_hdlname") or scope_name
        elif any(name.startswith(scope_name + ".") for name in module.get("netnames", {})):
            # Yosys can flatten and then optimize away $scopeinfo markers while
            # retaining scoped netnames such as ``u_core.debug_pc``. Those
            # names are sufficient to bind a bounded slice to this exact scope.
            module_name = scope_name
        else:
            return GateNetlistSlice(status="scope_missing")
        prefix = scope_name + "."
        break

    cells = module["cells"]
    netnames = module.get("netnames", {})
    selected = prefix + instance if instance else None
    scope_prefix = prefix
    if selected:
        cell = cells.get(selected)
        if cell is None:
            return GateNetlistSlice(status="target_missing")
        if cell["type"] == "$scopeinfo":
            scope_prefix = selected + "."
            module_name = cell.get("attributes", {}).get("module_hdlname") or selected
            selected = None

    connected: set[int] | None = None
    if net:
        target = netnames.get(prefix + net) or module["ports"].get(prefix + net)
        if target is None:
            return GateNetlistSlice(status="target_missing")
        connected = {bit for bit in target["bits"] if type(bit) is int}
    elif selected:
        connected = {bit for lanes in cells[selected]["connections"].values() for bit in lanes if type(bit) is int}
    elif scope_prefix:
        connected = {bit for name, record in netnames.items() if name.startswith(scope_prefix)
                     for bit in record["bits"] if type(bit) is int}

    rows: list[GateCell] = []
    total = 0
    for name, cell in cells.items():
        if cell["type"] == "$scopeinfo":
            continue
        pins = cell["connections"]
        if connected is not None and name != selected and not any(
            type(bit) is int and bit in connected for lanes in pins.values() for bit in lanes
        ):
            continue
        total += 1
        if len(rows) == MAX_CELLS and name != selected:
            continue
        directions = cell.get("port_directions", {})
        row = GateCell(name=name, type=cell["type"], pin_count=len(pins), pins=tuple(
            GatePin(pin=pin, direction=directions.get(pin, "—"), width=len(lanes), lanes=tuple(lanes[:32]))
            for pin, lanes in list(pins.items())[:MAX_PINS]
        ))
        if name == selected:
            rows.insert(0, row)
            del rows[MAX_CELLS:]
        else:
            rows.append(row)
    return GateNetlistSlice(module=module_name, flattened=bool(scope_prefix), total=total, rows=tuple(rows))
