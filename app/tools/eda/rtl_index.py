"""Hierarchical Yosys elaboration from staged revision sources in a managed container."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.errors import IsolationUnavailableError, SimulationResultError, ToolNotInstalledError
from app.models.rtl_bundle import BundleTextInput
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace
from app.sandbox.controller import HostSandboxController
from app.sandbox.models import ContainerSpec, ContainerState, MountSpec
from app.storage.artifact_store import sha256_of
from app.tools.eda.native_file import read_native_file

RECIPE = "yosys-hierarchical-proc@1"
MAX_INDEX_BYTES = 16 * 1024**2
MAX_NATIVE_BYTES = 32 * 1024**2
TIMEOUT = 75
_SourceLocation = re.compile(r"/input/rtl/(.+):(\d+)\.(\d+)-(\d+)\.(\d+)")
Bit = StrictInt | Literal["0", "1", "x", "z"]
Direction = Literal["input", "output", "inout"]


class IndexModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class SourceSpan(IndexModel):
    path: str
    start_line: Annotated[int, Field(ge=1)]
    start_column: Annotated[int, Field(ge=1)]
    end_line: Annotated[int, Field(ge=1)]
    end_column: Annotated[int, Field(ge=1)]


class Wire(IndexModel):
    bits: list[Bit]
    # Yosys writes the bit vector LSB-first even for ascending RTL declarations.
    offset: int = 0
    upto: bool = False
    source: list[SourceSpan] = Field(default_factory=list)


class Port(Wire):
    direction: Direction


class Instance(IndexModel):
    type: str
    pins: dict[str, Port]
    source: list[SourceSpan] = Field(default_factory=list)


class Module(IndexModel):
    name: str
    ports: dict[str, Port]
    wires: dict[str, Wire]
    instances: dict[str, Instance]
    source: list[SourceSpan] = Field(default_factory=list)
    blackbox: bool = False


class RtlIndex(IndexModel):
    schema_version: Literal[1] = 1
    recipe: Literal["yosys-hierarchical-proc@1"] = RECIPE
    design_id: str
    revision_id: str
    snapshot_hash: str
    top: str
    compiler: str
    native_checksum: str
    file_checksums: dict[str, str]
    modules: dict[str, Module]


class IndexUnavailable(Exception):
    def __init__(self, status: Literal["NOT_INSTALLED", "UNSUPPORTED", "TIMEOUT", "TOO_LARGE", "OOM"]) -> None:
        super().__init__(status)
        self.status = status


def render_index_script(bundle: BundleTextInput) -> str:
    root = "/input/rtl/"
    includes = [f"-I{root}{path}" for path in bundle.include_dirs]
    sources = [root + file.path for file in bundle.files if file.role == "source"]
    parameters = [f"-chparam {name} {value}" for name, value in sorted(bundle.parameters.items())]
    return "\n".join((
        " ".join(("read_verilog", "-sv", *includes, *sources)),
        " ".join(("hierarchy", "-check", "-top", bundle.top, *parameters)),
        "proc", "memory_collect", "write_json /output/elaborated.json",
    )) + "\n"


def _source(attrs: dict, file_lines: dict[str, int]) -> list[SourceSpan]:
    spans = []
    for entry in str(attrs.get("src", "")).split("|"):
        match = _SourceLocation.fullmatch(entry.strip())
        if match is None:
            continue
        path, start, column, end, end_column = match.groups()
        if path not in file_lines or not 0 < int(start) <= int(end) <= file_lines[path]:
            continue
        spans.append(SourceSpan(path=path, start_line=int(start), start_column=int(column),
                                end_line=int(end), end_column=int(end_column)))
    return spans


def _wire(net: dict, file_lines: dict[str, int]) -> Wire:
    return Wire(bits=net["bits"], offset=net.get("offset", 0), upto=bool(net.get("upto", 0)),
                source=_source(net.get("attributes", {}), file_lines))


def parse_index(raw: bytes, *, bundle: BundleTextInput, design_id: str,
                revision_id: str, snapshot_hash: str) -> RtlIndex:
    if len(raw) > MAX_NATIVE_BYTES:
        raise IndexUnavailable("TOO_LARGE")
    try:
        data = json.loads(raw)
        native = data["modules"]
        if bundle.top not in native:
            raise ValueError("elaboration output has no requested top")
        file_lines = {f.path: f.text.count("\n") + 1 for f in bundle.files}
        modules = {}
        for key, mod in native.items():
            attrs = mod.get("attributes", {})
            nets = mod.get("netnames", {})
            ports = {}
            for name, port in mod["ports"].items():
                wire = _wire(port, file_lines)
                declaration = nets.get(name, {})
                ports[name] = Port(bits=wire.bits, offset=wire.offset, upto=wire.upto,
                                   source=_source(declaration.get("attributes", {}), file_lines),
                                   direction=port["direction"])
            instances = {}
            for name, cell in mod.get("cells", {}).items():
                child = native.get(cell["type"])
                directions = cell.get("port_directions", {})
                pins = {}
                for pin, bits in cell["connections"].items():
                    child_port = child["ports"].get(pin) if child is not None else None
                    direction = child_port["direction"] if child_port is not None else directions.get(pin)
                    if direction is None:
                        continue
                    # Position in the child bit vector defines the port correspondence.
                    # A width mismatch can't support that correspondence.
                    if child_port is not None and len(child_port["bits"]) != len(bits):
                        raise ValueError("inconsistent elaborated instance port width")
                    pins[pin] = Port(direction=direction, bits=bits)
                instances[name] = Instance(type=cell["type"], pins=pins,
                                           source=_source(cell.get("attributes", {}), file_lines))
            modules[key] = Module(
                name=str(attrs.get("hdlname", key)), ports=ports, instances=instances,
                wires={name: _wire(net, file_lines) for name, net in nets.items()
                       if name not in ports and not net.get("hide_name", 0)},
                source=_source(attrs, file_lines),
                blackbox=str(attrs.get("blackbox", "0")).strip("0") != "",
            )
        index = RtlIndex(
            design_id=design_id, revision_id=revision_id, snapshot_hash=snapshot_hash, top=bundle.top,
            compiler=data["creator"], native_checksum=sha256_of(raw), modules=modules,
            file_checksums={file.path: sha256_of(file.text.encode("utf-8")) for file in bundle.files},
        )
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise IndexUnavailable("UNSUPPORTED") from exc
    if len(index.model_dump_json().encode("utf-8")) > MAX_INDEX_BYTES:
        raise IndexUnavailable("TOO_LARGE")
    return index


def elaborate(bundle: BundleTextInput, *, image: str, tenant: str, project: str,
              workspace: str, subject: str) -> bytes:
    if not image or os.name == "nt":
        raise IndexUnavailable("NOT_INSTALLED")
    executor = ProcessExecutor()
    controller = HostSandboxController(executor, required_digest=image)
    job_id = uuid4().hex
    try:
        resolved = controller.resolve_image(image, pull=False)
    except (ToolNotInstalledError, IsolationUnavailableError) as exc:
        raise IndexUnavailable("NOT_INSTALLED") from exc

    with RunWorkspace.create("synthesis", parent_run_id=job_id).active() as run:
        inputs, outputs = run.path / "input", run.path / "output"
        inputs.mkdir()
        outputs.mkdir()
        for file in bundle.files:
            target = inputs / "rtl" / file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(file.text.encode("utf-8"))
        (inputs / "elaborate.ys").write_text(render_index_script(bundle), encoding="utf-8")
        spec = ContainerSpec(
            job_id=job_id, attempt=1, fencing_token=1, tenant=tenant, project=project,
            workspace=workspace, subject=subject, owner="rtl-index", image=resolved.reference,
            argv=("timeout", f"{TIMEOUT}s", "yosys", "-Q", "-T", "-s", "/input/elaborate.ys"),
            mounts=(MountSpec(host_path=str(inputs), container_path="/input"),
                    MountSpec(host_path=str(outputs), container_path="/output", read_only=False)),
            workdir="/output", user=f"{os.getuid()}:{os.getgid()}",
            cpus=2, memory_mib=2048, pids_limit=96,
        )
        ref = controller.create(spec, image=resolved)
        try:
            controller.start(ref)
            controller.verify_observed(ref, spec)
            result = executor.run("docker.wait", positionals=(ref.container_id,), timeout_s=TIMEOUT + 5)
            if result.timed_out:
                raise IndexUnavailable("TIMEOUT")
            inspection = controller.inspect(ref)
            if inspection.oom_killed:
                raise IndexUnavailable("OOM")
            if inspection.exit_code == 124:
                raise IndexUnavailable("TIMEOUT")
            if inspection.exit_code == 127:
                raise IndexUnavailable("NOT_INSTALLED")
            if not result.ok or inspection.state != ContainerState.EXITED or inspection.exit_code != 0:
                raise IndexUnavailable("UNSUPPORTED")
            try:
                return read_native_file(outputs, "elaborated.json", limit=MAX_NATIVE_BYTES)
            except SimulationResultError as exc:
                if "越限" in str(exc):
                    raise IndexUnavailable("TOO_LARGE") from exc
                raise IndexUnavailable("UNSUPPORTED") from exc
        finally:
            inspection = controller.inspect(ref)
            if inspection.state != ContainerState.EXITED:
                controller.stop(ref)
            controller.remove(ref)
