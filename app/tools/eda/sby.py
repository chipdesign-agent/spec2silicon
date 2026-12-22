"""固定登记的 SBY 任务适配器；不从进程退出码或 stdout 推断形式结论。"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from app.errors import ChipDesignError, ConfigurationError, FormalReportError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus
from app.models.formal import FormalReport
from app.models.rtl_bundle import RTLBundle
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.evidence import artifact_file, require_isolation
from app.tools.eda.probe import EDAEnvironment, command_missing
from app.tools.eda.rtl_bundle import MaterializedBundle, materialize_bundle
from app.verification.packages.catalog import select_parameters
from app.verification.packages.formal import (
    RegisteredFormalTask,
    property_source,
    registered_formal_tasks,
    render_registered_task,
)

TASKS: dict[str, tuple[Literal["bmc", "prove", "cover"], int]] = {
    "fifo_bmc": ("bmc", 24), "fifo_prove": ("prove", 32), "fifo_cover": ("cover", 48),
    "async_fifo_bmc": ("bmc", 64), "apb_bmc": ("bmc", 32),
    "uart_bmc": ("bmc", 64), "spi_bmc": ("bmc", 64), "axi_lite_bmc": ("bmc", 32),
}

#: 单次形式归档的硬上限；超限时只截断 zip，原生 status 与引擎日志判定不受影响。
ARCHIVE_MAX_FILES = 2048
ARCHIVE_MAX_BYTES = 512 * 1024 ** 2

#: SBY 原生 ``<task>/status`` 的真实措辞。v0.70 写三字段（sby.py:523
#: ``print(f"{task.status} {task.retcode} {task.total_time}", file=f)``，其中 retcode 仅当
#: status 落在任务 expect 列表内才为 0）；更早的发行版只写单个 verdict。两种真实形态都保留，
#: 其它任何写法一律判为无法识别，不做猜测性放行。
_NATIVE_STATUS_RE = re.compile(
    r"^(PASS|FAIL|UNKNOWN|ERROR|TIMEOUT|CANCELLED)(?:\s+(\d+)\s+(\d+))?\s*$"
)

#: yosys-smtbmc 打印 cover 命中的唯一真实措辞（yosys-smtbmc:1950
#: ``print_msg("Reached cover statement in step %d at %s: %s" % (step, path, name))``）。
#: 这里只锚定 "Reached cover statement" 之后的整段原文，保留层级/标签与可能的 source 范围，
#: 具体标签匹配交给 :func:`registered_cover_hits`，不在此处编造固定格式。
_COVER_HIT_RE = re.compile(r"Reached cover statement\b(.+?)\s*$", re.MULTILINE)


def cover_hit_lines(log: str) -> list[str]:
    """逐行取出引擎日志里的原生 cover 命中记录；不匹配自制或推测的措辞。"""
    return [match.group(1).strip() for match in _COVER_HIT_RE.finditer(log)]


def parse_native_status(text: str) -> tuple[str, int | None]:
    """解析原生 status，返回 ``(verdict, retcode)``；``retcode`` 在旧格式下为 None。"""
    match = _NATIVE_STATUS_RE.match(text.strip())
    if match is None:
        raise FormalReportError("SBY 状态文件格式无法识别", raw=text.strip()[:80])
    return match.group(1), None if match.group(2) is None else int(match.group(2))


def engine_logs(directory: Path, mode: str) -> list[Path]:
    engine = directory / "engine_0"
    primary = engine / "logfile.txt"
    split = [engine / "logfile_basecase.txt", engine / "logfile_induction.txt"]
    if primary.is_file():
        return [primary] + [path for path in split if path.is_file()]
    if mode == "prove" and all(path.is_file() for path in split):
        return split
    raise FormalReportError("缺少 SBY 原生引擎日志；不生成替代 logfile")


def cross_check_assertions(sva: Path, inventory: Path) -> dict:
    return verify_assertion_inventory(sva.read_text("utf-8"), inventory.read_text("utf-8"))


def verify_assertion_inventory(source: str, inventory: str) -> dict:
    """对照固定 SVA 与优化前 RTLIL；也适用于按摘要读取的归档字节。"""
    source = re.sub(
        r"/\*.*?\*/|//[^\n]*", lambda m: "\n" * m.group(0).count("\n"), source, flags=re.S
    )
    labels = [
        {"name": match.group(1), "kind": match.group(2),
         "line": source[: match.start()].count("\n") + 1}
        for match in re.finditer(r"\b([A-Za-z_]\w*)\s*:\s*(assert|cover)\b", source)
    ]
    if not labels or len({item["name"] for item in labels}) != len(labels):
        raise FormalReportError("SVA 缺少属性或标签重复")
    if len(labels) != len(re.findall(r"\b(?:assert|cover)\s*(?:property\s*)?\(", source)):
        raise FormalReportError("SVA 存在未登记标签的属性")
    entries = []
    for match in re.finditer(
        r"^\s*cell\s+\$(assert|cover|check)\s+([^\n]+)\n(.*?)^\s*end\s*$", inventory, re.M | re.S
    ):
        flavor = match.group(1)
        if flavor == "check":
            value = re.search(r'parameter\s+\\FLAVOR\s+"(assert|cover)"', match.group(3))
            if value is None:
                continue
            flavor = value.group(1)
        entries.append({"kind": flavor, "cell": match.group(2),
                        "line": inventory[:match.start()].count("\n") + 1})
    expected = {kind: sum(item["kind"] == kind for item in labels) for kind in ("assert", "cover")}
    actual = {kind: sum(item["kind"] == kind for item in entries) for kind in expected}
    if actual != expected:
        raise FormalReportError(
            "SVA 与优化前 RTLIL 属性计数不一致", expected=expected, actual=actual
        )
    return {"assertions": actual["assert"], "covers": actual["cover"],
            "labels": labels, "rtlil_cells": entries, "scope": "优化前属性计数，非证明结论"}


def cross_check_registered_locations(task: RegisteredFormalTask, counts: dict, inventory: Path) -> None:
    verify_assertion_locations(task.design, counts, inventory.read_text(encoding="utf-8"))


def verify_assertion_locations(design: str, counts: dict, inventory: str) -> None:
    """每个属性匹配一个不同的 RTLIL 单元，通过原生 source 范围核对。"""
    cells = []
    for match in re.finditer(
        r"((?:^\s*attribute[^\n]*\n)*)^\s*cell\s+\$(assert|cover|check)\s+[^\n]+\n(.*?)^\s*end\s*$",
        inventory, re.MULTILINE | re.DOTALL,
    ):
        attributes, kind, body = match.groups()
        if kind == "check":
            flavor = re.search(r'parameter\s+\\FLAVOR\s+"(assert|cover)"', body)
            if flavor is None:
                continue
            kind = flavor.group(1)
        source = re.search(r'attribute\s+\\src\s+"([^"]+)"', attributes)
        cells.append((kind, "" if source is None else source.group(1)))
    used: set[int] = set()
    for label in counts["labels"]:
        matched = [index for index, (kind, source) in enumerate(cells) if kind == label["kind"] and any(
            Path(path).name == f"{design}_sva.sv" and int(start) <= label["line"] <= int(end)
            for path, start, end in re.findall(r"([^\s|]+):(\d+)\.\d+-(\d+)\.\d+", source)
        )]
        if len(matched) != 1 or matched[0] in used:
            raise FormalReportError("登记属性缺少唯一原生 source 单元映射", property=label["name"])
        used.add(matched[0])


def cover_hits_for_design(design: str, counts: dict, log: str) -> tuple[str, ...]:
    """把引擎日志里的原生 cover 命中行逐条对应到 SVA 标签。"""
    reached = set(cover_hit_lines(log))
    hits = []
    for label in counts["labels"]:
        if label["kind"] != "cover":
            continue
        matches = [location for location in reached
                   if re.search(r"\b" + re.escape(label["name"]) + r"\b", location) or any(
            Path(path).name == f"{design}_sva.sv" and int(start) <= label["line"] <= int(end)
            for path, start, end in re.findall(r"([^\s|]+):(\d+)\.\d+-(\d+)\.\d+", location)
        )]
        if len(matches) == 1:
            hits.append(label["name"])
    return tuple(hits)


def registered_cover_hits(task: RegisteredFormalTask, counts: dict, log: str) -> tuple[str, ...]:
    return cover_hits_for_design(task.design, counts, log)


def read_status(directory: Path, mode: str, *, expected_covers: int = 5) -> str:
    """严格要求 SBY 自己生成的 status 与引擎日志，不补造缺失文件。"""
    try:
        status = (directory / "status").read_text(encoding="utf-8")
        log = "\n".join(path.read_text(encoding="utf-8") for path in engine_logs(directory, mode))
    except (OSError, UnicodeError) as exc:
        raise FormalReportError(
            "SBY 状态或 engine_0/logfile.txt 缺失", path=str(directory)
        ) from exc
    return verify_native_status(status, log, mode, expected_covers=expected_covers)


def verify_native_status(status_text: str, log: str, mode: str, *, expected_covers: int = 5) -> str:
    """从已归档的真实 status 和原生引擎日志判读，不依赖主机文件路径。"""
    verdict, retcode = parse_native_status(status_text)
    if mode not in {"bmc", "prove", "cover"}:
        raise FormalReportError("未登记的 SBY 任务模式", mode=mode)
    if verdict in {"TIMEOUT", "CANCELLED"}:
        raise FormalReportError("SBY 任务超时或被取消，不构成形式结论", status=verdict)
    status = verdict
    if status not in {"PASS", "FAIL", "UNKNOWN", "ERROR"} or not log.strip():
        raise FormalReportError("SBY 状态非法或引擎日志为空", status=status)
    if status == "PASS" and retcode not in (None, 0):
        raise FormalReportError("status 报 PASS 但原生退出码非 0，两份证据矛盾", retcode=retcode)
    statuses = re.findall(r"Status:\s*(PASSED|FAILED|UNKNOWN)", log, re.IGNORECASE)
    if status == "PASS":
        if not statuses or any(value.upper() != "PASSED" for value in statuses):
            raise FormalReportError("PASS 与引擎日志不一致")
        if re.search(r"\b(?:timeout|timed out)\b", log, re.IGNORECASE):
            raise FormalReportError("PASS 日志含超时记录")
        if mode == "prove" and not re.search(r"(?:temporal )?induction successful", log, re.IGNORECASE):
            raise FormalReportError("prove 缺少归纳步成功证据，不接受仅 base case")
        if mode == "cover":
            reached = set(cover_hit_lines(log))
            if expected_covers <= 0 or len(reached) != expected_covers:
                raise FormalReportError("cover 命中记录与 SVA 覆盖点数量不一致")
    elif status == "FAIL" and not any(value.upper() == "FAILED" for value in statuses):
        raise FormalReportError("FAIL 缺少引擎失败证据")
    return status


def render_bundle_task(config: str, design: str, materialized: MaterializedBundle,
                       workspace: Path) -> str:
    """只改变登记任务的输入绑定；模式、深度、引擎、假设和属性保持原样。"""
    source_lines = re.findall(r"^read_slang[^\n]*$", config, re.M)
    if len(source_lines) != 1 or config.count("[files]") != 1:
        raise ConfigurationError("登记形式任务缺少唯一read_slang或files段")
    expected = f"read_slang --top {design} -D FORMAL {design}.sv {design}_sva.sv"
    if source_lines[0] != expected:
        raise ConfigurationError("登记形式任务输入模板不匹配，不改写自由脚本")
    bundle = materialized.bundle
    prefix = materialized.root.relative_to(workspace).as_posix()
    sources = [f"{prefix}/{item.path}" for item in bundle.files if item.role == "source"]
    includes = [f"{prefix}" if path == "." else f"{prefix}/{path}" for path in bundle.include_dirs]
    read = f"read_slang --top {design} -D FORMAL "
    read += " ".join(f"-G{key}={value}" for key, value in sorted(bundle.parameters.items()))
    read += " " + " ".join(f"-I{path}" for path in includes)
    read += " " + " ".join((*sources, f"{design}_sva.sv"))
    script = config.split("[files]", 1)[0].replace(expected, read)
    files = [f"{prefix}/{item.path} ../{prefix}/{item.path}" for item in bundle.files]
    return script + "[files]\n" + "\n".join((*files, f"{design}_sva.sv")) + "\n"


class SbyRunner:
    def __init__(self, executor: ProcessExecutor, store: ArtifactStore) -> None:
        self.executor = executor
        self.store = store

    def run(self, formal_task: str, *, run_id: str = "formal",
            environment: EDAEnvironment | None = None, untrusted: bool = True,
            rtl: ArtifactRef | None = None, bundle: RTLBundle | None = None,
            verification_package: str = "legacy", verification_digest: str | None = None,
            specification_digest: str | None = None) -> FormalReport:
        registered = None
        if verification_package == "enhanced-v1":
            if bundle is None:
                raise ConfigurationError("增强形式任务必须绑定完整工程")
            inventory = {task.id: task for task in registered_formal_tasks(bundle.top, bundle.parameters)}
            registered = inventory.get(formal_task)
            if registered is None:
                raise ConfigurationError("形式任务未在该参数 Profile 登记", task=formal_task)
            mode, depth, design = registered.mode, registered.depth, registered.design
        else:
            if verification_package != "legacy" or formal_task not in TASKS:
                raise ConfigurationError("形式任务未登记", task=formal_task)
            mode, depth = TASKS[formal_task]
            design = formal_task.rsplit("_", 1)[0]
        if bundle is not None:
            if bundle.top != design or (rtl is not None and rtl != bundle.entry):
                raise ConfigurationError("形式任务工程与entry/top不一致")
            select_parameters(design, verification_package, bundle.parameters)
            rtl = bundle.entry
        workspace = RunWorkspace.create("formal", parent_run_id=run_id)
        with workspace.active():
            executor = self.executor.for_workspace(workspace.path)
            isolation = "docker" if executor.sandboxed else "none"
            payload = (
                environment.model_dump(mode="json") if environment
                else {"status": "NOT_INSTALLED", "reason": "未探测"}
            )
            environment_ref = self.store.put_json(
                run_id=workspace.run_id, name="environment",
                payload=payload,
                kind=ArtifactKind.ENVIRONMENT,
            )
            common = dict(tasks=(formal_task,), mode=mode, depth=depth,
                          workspace=str(workspace.path), isolation=isolation,
                          environment_artifact=environment_ref,
                          bundle_digest=bundle.digest if bundle is not None else None,
                          verification_package=verification_package,
                          parameters=bundle.parameters if bundle is not None else None,
                          rtl=rtl, rtl_source="candidate" if rtl is not None else "golden")
            if registered is not None:
                common.update(schema_version=2, task_manifest=registered,
                              verification_digest=verification_digest, specification_digest=specification_digest)
                common["manifest_artifact"] = self.store.put_json(
                    run_id=workspace.run_id, name="task_manifest", payload=registered.model_dump(mode="json"),
                    kind=ArtifactKind.FORMAL, filename="task_manifest.json",
                )
            if environment is None:
                report = FormalReport(
                    **common, tool_status=ToolStatus.NOT_INSTALLED,
                    reason="工具组合未显式探测，拒绝启动 SBY",
                )
                return self._save(report, workspace)
            if environment.isolation != isolation or environment.image != executor.sandbox_image:
                raise ConfigurationError("探测报告与当前隔离环境不一致")
            required = [environment.items.get(name) for name in ("yosys", "sby", "slang", "z3")]
            ready = [item for item in required if item is not None and item.status == "OK"]
            if environment.formal_status != "OK" or len(ready) != len(required):
                not_installed = [
                    item for item in required
                    if item is None or item.status == "NOT_INSTALLED"
                ]
                status = "NOT_INSTALLED" if not_installed else "UNSUPPORTED"
                report = FormalReport(
                    **common, tool_status=ToolStatus(status),
                    reason="登记任务需要 yosys/slang/sby/z3；候选替代工具不自动改写任务",
                )
                return self._save(report, workspace)
            if rtl is not None:
                # 输入类型/大小先于隔离检查 fail-fast：非法候选不进入任何执行路径。
                if rtl.kind is not ArtifactKind.RTL or (bundle is None and rtl.filename != f"{design}.sv"):
                    raise ConfigurationError(
                        "候选 RTL 必须是 <design>.sv 的 RTL Artifact",
                        design=design, filename=rtl.filename, kind=rtl.kind.value,
                    )
                if not 0 < rtl.size_bytes <= 1024 * 1024:
                    raise ConfigurationError("候选 RTL 为空或超过 1 MiB 限额",
                                             size_bytes=rtl.size_bytes)
            require_isolation(executor, untrusted=untrusted)
            source = repository_root() / "examples" / design
            formal_dir = workspace.path / "formal"
            formal_dir.mkdir()
            (workspace.path / "rtl").mkdir()
            materialized = (materialize_bundle(self.store, workspace.path / "rtl", bundle)
                            if bundle is not None else None)
            if rtl is None:
                rtl_data = (source / f"rtl/{design}.sv").read_bytes()
                rtl_source: Literal["golden", "candidate"] = "golden"
            else:
                # read_bytes 会校验 checksum：内容被替换时不会带病进入证明。
                rtl_data = self.store.read_bytes(rtl)
                rtl_source = "candidate"
            if registered is None:
                sva_data = (source / f"formal/{design}_sva.sv").read_bytes()
                config_data = (source / f"formal/{formal_task}.sby").read_bytes()
            else:
                raw_sva = (repository_root() / registered.source).read_text(encoding="utf-8")
                inputs_source = self.store.put_text(
                    run_id=workspace.run_id, name="registered_properties", text=raw_sva,
                    kind=ArtifactKind.FORMAL, filename=f"{design}_registered.sv",
                )
                sva_data = property_source(raw_sva, registered).encode("utf-8")
                prefix = materialized.root.relative_to(workspace.path).as_posix()
                config_data = render_registered_task(
                    (repository_root() / registered.template).read_text(encoding="utf-8"), registered,
                    sources=tuple(f"{prefix}/{item.path}" for item in bundle.files if item.role == "source"),
                    files=tuple(f"{prefix}/{item.path} ../{prefix}/{item.path}" for item in bundle.files),
                    include_dirs=tuple(prefix if path == "." else f"{prefix}/{path}" for path in bundle.include_dirs),
                ).encode("utf-8")
            sources = (
                *((((f"rtl/{design}.sv", rtl_data),)) if bundle is None else ()),
                (f"formal/{design}_sva.sv", sva_data),
                (f"formal/{formal_task}.sby", config_data),
            )
            inputs = [item.artifact for item in bundle.files] if bundle is not None else []
            if registered is not None:
                inputs.extend((inputs_source, common["manifest_artifact"]))
            if bundle is not None:
                inputs.append(self.store.put_json(
                    run_id=workspace.run_id, name="bundle_manifest",
                    payload=bundle.model_dump(mode="json"), kind=ArtifactKind.FORMAL,
                ))
            for relative, data in sources:
                with (workspace.path / relative).open("xb") as stream:
                    stream.write(data)
                inputs.append(self.store.put_bytes(
                    run_id=workspace.run_id, name="input_" + Path(relative).stem,
                    filename=Path(relative).name, data=data, kind=ArtifactKind.FORMAL,
                ))
            rtl_ref = (bundle.entry if bundle is not None else
                       next(ref for ref in inputs if ref.filename == f"{design}.sv"))
            proven = dict(common, rtl=rtl_ref, rtl_source=rtl_source)
            config = (formal_dir / f"{formal_task}.sby").read_text(encoding="utf-8")
            if (f"mode {mode}\n" not in config or f"depth {depth}\n" not in config
                    or "smtbmc z3\n" not in config):
                raise ConfigurationError("固定任务参数已改变，需要显式更新任务登记")
            # 仅增加优化前证据导出，不改模式、深度、假设、属性或求解器。
            prep = f"prep -top {registered.top if registered is not None else design}"
            if config.count(prep) != 1:
                raise ConfigurationError("固定形式脚本缺少唯一 prep 阶段")
            if materialized is not None and registered is None:
                config = render_bundle_task(config, design, materialized, workspace.path)
            staged = (config if registered is not None else
                      config.replace(prep, "write_rtlil assertion_inventory.il\n" + prep))
            derived = formal_dir / "checked.sby"
            with derived.open("x", encoding="utf-8") as handle:
                handle.write(staged)
            inputs.append(artifact_file(self.store, workspace.run_id, workspace.path,
                                       "formal/checked.sby", kind=ArtifactKind.FORMAL))
            try:
                execution = executor.run("sby.task", cwd=formal_dir, positionals=("checked.sby",))
            except ToolNotInstalledError as exc:
                return self._save(FormalReport(**proven, tool_status=ToolStatus.NOT_INSTALLED,
                    reason=exc.message, input_artifacts=tuple(inputs)), workspace)
            execution_ref = self.store.put_json(
                run_id=workspace.run_id, name="execution",
                payload=execution.model_dump(mode="json"), kind=ArtifactKind.LOG,
            )
            output = formal_dir / "checked"
            # 即使任务错误也保留全部实际生成文件，不删除、不覆盖失败版本。
            archive = workspace.path / "formal-history.zip"
            archive_files = 0
            archive_bytes = 0
            archive_complete = True
            with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as archive_writer:
                if output.is_dir():
                    for path in sorted(output.rglob("*")):
                        outside = not path.resolve().is_relative_to(output.resolve())
                        if path.is_symlink() or outside:
                            raise FormalReportError("形式产物含越界链接")
                        if not path.is_file():
                            continue
                        size = path.stat().st_size
                        if (archive_files >= ARCHIVE_MAX_FILES
                                or archive_bytes + size > ARCHIVE_MAX_BYTES):
                            # 只截断归档本身：原生 status / 引擎日志 / trace 判定不变。
                            archive_complete = False
                            break
                        archive_writer.write(path, path.relative_to(output).as_posix())
                        archive_files += 1
                        archive_bytes += size
            archive_stats = {"archive_files": archive_files, "archive_bytes": archive_bytes,
                             "archive_complete": archive_complete}
            limit_note = ("" if archive_complete else
                          f"形式历史归档超过 {ARCHIVE_MAX_FILES} 个文件或 "
                          f"{ARCHIVE_MAX_BYTES} 字节上限，仅截断归档")
            archive_ref = self.store.put_file(run_id=workspace.run_id, name="history",
                                              source=archive, kind=ArtifactKind.FORMAL)
            if not (output / "status").is_file() and execution.exit_code != 0:
                return self._save(FormalReport(**proven, **archive_stats,
                    tool_status=(
                        ToolStatus.NOT_INSTALLED if command_missing(execution)
                        else ToolStatus.UNSUPPORTED
                    ),
                    reason="; ".join(filter(None, (
                        "SBY 未生成状态文件；保留工具链原始报错，不补造形式状态",
                        limit_note,
                    ))),
                    archive_artifact=archive_ref, execution_artifact=execution_ref,
                    input_artifacts=tuple(inputs)), workspace)
            retained = [archive_ref, execution_ref, environment_ref, *inputs]
            try:
                # 解析前先归档原生状态与日志；判读失败不能丢失真实产物。
                status_ref = self.store.put_file(run_id=workspace.run_id, name="status",
                    source=output / "status", kind=ArtifactKind.FORMAL)
                retained.append(status_ref)
                logs = tuple(artifact_file(self.store, workspace.run_id, workspace.path,
                    path.relative_to(workspace.path).as_posix(), kind=ArtifactKind.LOG)
                    for path in engine_logs(output, mode))
                retained.extend(logs)
                inventories = list(output.rglob("assertion_inventory.il"))
                if len(inventories) != 1:
                    raise FormalReportError("SBY 缺少唯一优化前属性清单")
                inventory_ref = artifact_file(self.store, workspace.run_id, workspace.path,
                    inventories[0].relative_to(workspace.path).as_posix(), kind=ArtifactKind.FORMAL)
                retained.append(inventory_ref)
                counts = verify_assertion_inventory(
                    (formal_dir / f"{design}_sva.sv").read_text(encoding="utf-8"),
                    self.store.read_text(inventory_ref),
                )
                if registered is not None:
                    expected = {(item.name, item.kind) for item in registered.properties}
                    if {(item["name"], item["kind"]) for item in counts["labels"]} != expected:
                        raise FormalReportError("原生属性库存与登记 manifest 不一致")
                    verify_assertion_locations(registered.design, counts, self.store.read_text(inventory_ref))
                    counts["task_manifest_digest"] = registered.digest
                counts["inventory"] = inventory_ref.model_dump(mode="json")
                count_ref = self.store.put_json(
                    run_id=workspace.run_id, name="assertion_check", payload=counts,
                    kind=ArtifactKind.FORMAL,
                )
                retained.append(count_ref)
                traces = tuple(artifact_file(self.store, workspace.run_id, workspace.path,
                    path.relative_to(workspace.path).as_posix(), kind=ArtifactKind.WAVEFORM)
                    for path in sorted(output.rglob("trace*")) if path.is_file()
                    and path.suffix in {".vcd", ".fst", ".yw", ".v", ".smtc"})
                retained.extend(traces)
                log = "\n".join(self.store.read_text(ref) for ref in logs)
                status = verify_native_status(self.store.read_text(status_ref), log, mode,
                                              expected_covers=counts["covers"])
                if execution.timed_out or (status == "PASS" and execution.exit_code != 0):
                    raise FormalReportError("执行状态与形式报告矛盾")
                report = FormalReport(
                    **proven, **archive_stats, tool_status=ToolStatus.OK, status=status,
                    reason=limit_note, status_artifact=status_ref,
                    log_artifact=logs[0], engine_log_artifacts=logs, trace_artifacts=traces,
                    assertion_count=counts["assertions"], cover_count=counts["covers"],
                    cover_hits=(cover_hits_for_design(design, counts, log)
                                if mode == "cover" else ()),
                    assertion_check_artifact=count_ref,
                    archive_artifact=archive_ref, execution_artifact=execution_ref,
                    input_artifacts=tuple(inputs),
                )
            except (ChipDesignError, OSError, ValueError, ValidationError) as exc:
                raise FormalReportError("形式原生证据无法判读，已保留原始产物",
                    artifacts=[ref.model_dump(mode="json") for ref in retained],
                    reason=str(exc), timed_out=execution.timed_out) from exc
            return self._save(report, workspace)

    def _save(self, report: FormalReport, workspace: RunWorkspace) -> FormalReport:
        with (workspace.path / "report.json").open("x", encoding="utf-8") as stream:
            json.dump(report.model_dump(mode="json"), stream, ensure_ascii=False, indent=2)
        self.store.put_json(run_id=workspace.run_id, name="report",
                            payload=report.model_dump(mode="json"), kind=ArtifactKind.FORMAL)
        return report
