"""有界 netlistsvg 导出；超限不启动渲染器，SVG 仅供隔离图片预览。"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.evidence import artifact_file, execution_artifact, require_isolation
from app.tools.eda.probe import command_missing


class SchematicReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT", "TOO_LARGE"]
    reason: str = ""
    run_id: str | None = None
    cells: int | None = None
    connection_bits: int | None = None
    isolation: str
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)


def strip_css_comments(text: str) -> str:
    """删除合法 CSS 注释；未闭合注释直接拒绝（不能靠截断掩盖转义或 at-rule）。"""
    if "/*" not in text:
        return text
    parts: list[str] = []
    index = 0
    while True:
        start = text.find("/*", index)
        if start < 0:
            parts.append(text[index:])
            return "".join(parts)
        end = text.find("*/", start + 2)
        if end < 0:
            raise ConfigurationError("SVG 样式注释未闭合")
        parts.append(text[index:start])
        index = end + 2


#: 剥除注释后仍拒绝：转义、at-rule 与主动样式行为。
_CSS_FORBIDDEN = re.compile(r"\\|@|expression\s*\(|-moz-binding|behavior\s*:", re.I)
#: 外部样式/脚本引用（局部 ``url(#id)`` 除外）。
_EXTERNAL_STYLE = re.compile(
    r"@import|javascript:|vbscript:|expression\s*\(|url\(\s*['\"]?(?!#)", re.I
)


def validate_svg(data: bytes) -> None:
    doctype = re.search(br"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", data, re.I) is not None
    if len(data) > 16 * 1024**2 or doctype or b"\x00" in data:
        raise ConfigurationError("SVG 含外部实体声明或超过限额")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ConfigurationError("渲染器未产生有效 SVG") from exc
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ConfigurationError("渲染器输出不是 SVG")
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        active = {"script", "foreignobject", "iframe", "set", "image", "a"}
        if tag.startswith("animate") or tag in active:
            raise ConfigurationError("SVG 含主动内容", tag=tag)
        for key, value in node.attrib.items():
            local = key.rsplit("}", 1)[-1].lower()
            if local.startswith("on") or (local == "href" and not value.startswith("#")):
                raise ConfigurationError("SVG 含事件或外部引用")
        css = (node.text or "") if tag == "style" else node.attrib.get("style", "")
        normalized = strip_css_comments(css)
        if _CSS_FORBIDDEN.search(normalized):
            raise ConfigurationError("SVG 样式含转义、at-rule 或主动行为，拒绝作为预览产物")
        text = strip_css_comments(" ".join(node.attrib.values()) + " " + (node.text or ""))
        if _EXTERNAL_STYLE.search(text):
            raise ConfigurationError("SVG 含外部样式资源")


NETLIST_MAX_BYTES = 8 * 1024**2


def measure_netlist(raw: bytes, *, max_bytes: int = NETLIST_MAX_BYTES) -> tuple[int, int]:
    """只度量 Yosys write_json 中的真实 cell 与位连接；拒绝歧义 JSON。"""
    if not 0 < len(raw) <= max_bytes:
        raise ConfigurationError("JSON 网表缺失或超过限额")

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("网表对象含重复键")
            result[key] = value
        return result

    def connection_width(value: object) -> int:
        if not isinstance(value, list) or any(
            not ((type(bit) is int and bit >= 0) or (isinstance(bit, str) and bit in {"0", "1", "x", "z"}))
            for bit in value
        ):
            raise ValueError("网表连接必须是位向量")
        return len(value)

    try:
        modules = json.loads(raw, object_pairs_hook=unique)["modules"]
        if not isinstance(modules, dict) or not modules:
            raise ValueError("缺少 modules")
        cells, bits = 0, 0
        for module in modules.values():
            if not isinstance(module["cells"], dict) or not isinstance(module["ports"], dict):
                raise ValueError("缺少 cell 或 port 表")
            cells += len(module["cells"])
            for cell in module["cells"].values():
                bits += sum(connection_width(value) for value in cell["connections"].values())
            bits += sum(connection_width(port["bits"]) for port in module["ports"].values())
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise ConfigurationError("不是受支持的 Yosys write_json 网表") from exc
    return cells, bits


def export_schematic(executor: ProcessExecutor, store: ArtifactStore, *, netlist: ArtifactRef,
                     max_cells: int = 500, max_bits: int = 20000,
                     untrusted: bool = True) -> SchematicReport:
    isolation = "docker" if executor.sandboxed else "none"
    if not 1 <= max_cells <= 5000 or not 1 <= max_bits <= 200000:
        raise ConfigurationError("电路图规模阈值超过服务上限")
    path: Path = store.path_of(netlist)
    if netlist.size_bytes > NETLIST_MAX_BYTES or path.stat().st_size > NETLIST_MAX_BYTES:
        return SchematicReport(status="TOO_LARGE", reason="过大不渲染", isolation=isolation)
    raw = store.read_bytes(netlist)
    cells, bits = measure_netlist(raw)
    if cells > max_cells or bits > max_bits:
        return SchematicReport(status="TOO_LARGE", reason="过大不渲染", cells=cells,
                               connection_bits=bits, isolation=isolation)
    require_isolation(executor, untrusted=untrusted)
    workspace = RunWorkspace.create("schematic")
    refs = {"netlist": netlist}
    status, reason = "ERROR", ""
    with workspace.active():
        with (workspace.path / "netlist.json").open("xb") as handle:
            handle.write(raw)
        try:
            result = executor.for_workspace(workspace.path).run(
                "netlistsvg.render", positionals=("netlist.json",))
        except ToolNotInstalledError as exc:
            status, reason = "NOT_INSTALLED", exc.message
        else:
            refs["execution"] = execution_artifact(store, workspace.run_id, result)
            if command_missing(result):
                status, reason = "NOT_INSTALLED", "执行环境中缺少 netlistsvg"
            elif result.timed_out:
                status, reason = "TIMEOUT", "电路图渲染超时"
            elif result.exit_code:
                status, reason = "UNSUPPORTED", "netlistsvg 拒绝网表；原始输出已归档"
            else:
                try:
                    svg = workspace.path / "schematic.svg"
                    if svg.is_symlink() or not svg.is_file():
                        raise ConfigurationError("SVG 缺失、非法或超过限额")
                    if not 0 < svg.stat().st_size <= 16 * 1024**2:
                        raise ConfigurationError("SVG 缺失、非法或超过限额")
                    validate_svg(svg.read_bytes())
                    refs["svg"] = artifact_file(
                        store, workspace.run_id, workspace.path, "schematic.svg"
                    )
                    status = "OK"
                except ConfigurationError as exc:
                    status, reason = "ERROR", exc.message
    report = SchematicReport(status=status, reason=reason, run_id=workspace.run_id,
        cells=cells, connection_bits=bits, isolation=isolation, artifacts=refs)
    store.put_json(
        run_id=workspace.run_id, name="schematic_report", payload=report.model_dump(mode="json")
    )
    return report
