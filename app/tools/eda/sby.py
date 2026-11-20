"""固定登记的 SBY 任务适配器；不从进程退出码或 stdout 推断形式结论。"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Literal

from app.errors import ConfigurationError, FormalReportError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus
from app.models.formal import FormalReport
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.evidence import artifact_file, require_isolation
from app.tools.eda.probe import EDAEnvironment, command_missing

TASKS: dict[str, tuple[Literal["bmc", "prove", "cover"], int]] = {
    "fifo_bmc": ("bmc", 24), "fifo_prove": ("prove", 32), "fifo_cover": ("cover", 48),
    "async_fifo_bmc": ("bmc", 64), "apb_bmc": ("bmc", 32),
    "uart_bmc": ("bmc", 64), "spi_bmc": ("bmc", 64), "axi_lite_bmc": ("bmc", 32),
}

#: 单次形式归档的硬上限；超限时只截断 zip，原生 status 与引擎日志判定不受影响。
ARCHIVE_MAX_FILES = 2048
ARCHIVE_MAX_BYTES = 512 * 1024 ** 2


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
    """对照 SVA 有名属性与 read_slang 后、优化前的 RTLIL 原始单元。"""
    source = sva.read_text("utf-8")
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
    text = inventory.read_text("utf-8")
    entries = []
    for match in re.finditer(
        r"^\s*cell\s+\$(assert|cover|check)\s+([^\n]+)\n(.*?)^\s*end\s*$", text, re.M | re.S
    ):
        flavor = match.group(1)
        if flavor == "check":
            value = re.search(r'parameter\s+\\FLAVOR\s+"(assert|cover)"', match.group(3))
            if value is None:
                continue
            flavor = value.group(1)
        entries.append({"kind": flavor, "cell": match.group(2),
                        "line": text[:match.start()].count("\n") + 1})
    expected = {kind: sum(item["kind"] == kind for item in labels) for kind in ("assert", "cover")}
    actual = {kind: sum(item["kind"] == kind for item in entries) for kind in expected}
    if actual != expected:
        raise FormalReportError(
            "SVA 与优化前 RTLIL 属性计数不一致", expected=expected, actual=actual
        )
    return {"assertions": actual["assert"], "covers": actual["cover"],
            "labels": labels, "rtlil_cells": entries, "scope": "优化前属性计数，非证明结论"}


def read_status(directory: Path, mode: str, *, expected_covers: int = 5) -> str:
    """严格要求 SBY 自己生成的 status 与引擎日志，不补造缺失文件。"""
    try:
        status = (directory / "status").read_text(encoding="utf-8").strip()
        log = "\n".join(path.read_text(encoding="utf-8") for path in engine_logs(directory, mode))
    except (OSError, UnicodeError) as exc:
        raise FormalReportError(
            "SBY 状态或 engine_0/logfile.txt 缺失", path=str(directory)
        ) from exc
    if status not in {"PASS", "FAIL", "UNKNOWN", "ERROR"} or not log.strip():
        raise FormalReportError("SBY 状态非法或引擎日志为空", status=status)
    statuses = re.findall(r"Status:\s*(PASSED|FAILED|UNKNOWN)", log, re.IGNORECASE)
    if status == "PASS":
        if not statuses or any(value.upper() != "PASSED" for value in statuses):
            raise FormalReportError("PASS 与引擎日志不一致")
        if re.search(r"\b(?:timeout|timed out)\b", log, re.IGNORECASE):
            raise FormalReportError("PASS 日志含超时记录")
        if mode == "prove":
            induction = directory / "engine_0" / "logfile_induction.txt"
            detail = log + (induction.read_text(encoding="utf-8") if induction.is_file() else "")
            if not re.search(r"(?:temporal )?induction successful", detail, re.IGNORECASE):
                raise FormalReportError("prove 缺少归纳步成功证据，不接受仅 base case")
        if mode == "cover":
            reached = set(
                re.findall(r"Reached cover statement at (.+?)(?: in step|$)", log, re.MULTILINE)
            )
            if expected_covers <= 0 or len(reached) != expected_covers:
                raise FormalReportError("cover 命中记录与 SVA 覆盖点数量不一致")
    elif status == "FAIL" and not any(value.upper() == "FAILED" for value in statuses):
        raise FormalReportError("FAIL 缺少引擎失败证据")
    return status


class SbyRunner:
    def __init__(self, executor: ProcessExecutor, store: ArtifactStore) -> None:
        self.executor = executor
        self.store = store

    def run(self, formal_task: str, *, run_id: str = "formal",
            environment: EDAEnvironment | None = None, untrusted: bool = True,
            rtl: ArtifactRef | None = None) -> FormalReport:
        if formal_task not in TASKS:
            raise ConfigurationError("形式任务未登记", task=formal_task)
        mode, depth = TASKS[formal_task]
        design = formal_task.rsplit("_", 1)[0]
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
                          environment_artifact=environment_ref)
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
                if rtl.kind is not ArtifactKind.RTL or rtl.filename != f"{design}.sv":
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
            if rtl is None:
                rtl_data = (source / f"rtl/{design}.sv").read_bytes()
                rtl_source: Literal["golden", "candidate"] = "golden"
            else:
                # read_bytes 会校验 checksum：内容被替换时不会带病进入证明。
                rtl_data = self.store.read_bytes(rtl)
                rtl_source = "candidate"
            sources = (
                (f"rtl/{design}.sv", rtl_data),
                (f"formal/{design}_sva.sv", (source / f"formal/{design}_sva.sv").read_bytes()),
                (f"formal/{formal_task}.sby",
                 (source / f"formal/{formal_task}.sby").read_bytes()),
            )
            inputs = []
            for relative, data in sources:
                with (workspace.path / relative).open("xb") as stream:
                    stream.write(data)
                inputs.append(self.store.put_bytes(
                    run_id=workspace.run_id, name="input_" + Path(relative).stem,
                    filename=Path(relative).name, data=data, kind=ArtifactKind.FORMAL,
                ))
            rtl_ref = next(ref for ref in inputs if ref.filename == f"{design}.sv")
            proven = dict(common, rtl=rtl_ref, rtl_source=rtl_source)
            config = (formal_dir / f"{formal_task}.sby").read_text(encoding="utf-8")
            if (f"mode {mode}\n" not in config or f"depth {depth}\n" not in config
                    or "smtbmc z3\n" not in config):
                raise ConfigurationError("固定任务参数已改变，需要显式更新任务登记")
            # 仅增加优化前证据导出，不改模式、深度、假设、属性或求解器。
            prep = f"prep -top {design}"
            if config.count(prep) != 1:
                raise ConfigurationError("固定形式脚本缺少唯一 prep 阶段")
            staged = config.replace(prep, "write_rtlil assertion_inventory.il\n" + prep)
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
            with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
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
                        bundle.write(path, path.relative_to(output).as_posix())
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
            inventories = list(output.rglob("assertion_inventory.il"))
            if len(inventories) != 1:
                raise FormalReportError("SBY 缺少唯一优化前属性清单", archive=archive_ref.uri)
            inventory_ref = artifact_file(self.store, workspace.run_id, workspace.path,
                inventories[0].relative_to(workspace.path).as_posix(), kind=ArtifactKind.FORMAL)
            counts = cross_check_assertions(formal_dir / f"{design}_sva.sv", inventories[0])
            counts["inventory"] = inventory_ref.model_dump(mode="json")
            count_ref = self.store.put_json(
                run_id=workspace.run_id, name="assertion_check", payload=counts,
                kind=ArtifactKind.FORMAL,
            )
            traces = tuple(artifact_file(self.store, workspace.run_id, workspace.path,
                path.relative_to(workspace.path).as_posix(), kind=ArtifactKind.WAVEFORM)
                for path in sorted(output.rglob("trace*")) if path.is_file()
                and path.suffix in {".vcd", ".fst", ".yw", ".v", ".smtc"})
            logs = tuple(artifact_file(self.store, workspace.run_id, workspace.path,
                path.relative_to(workspace.path).as_posix(), kind=ArtifactKind.LOG)
                for path in engine_logs(output, mode))
            status = read_status(output, mode, expected_covers=counts["covers"])
            if execution.timed_out or (status == "PASS" and execution.exit_code != 0):
                raise FormalReportError("执行状态与形式报告矛盾", archive=archive_ref.uri)
            report = FormalReport(
                **proven, **archive_stats, tool_status=ToolStatus.OK, status=status,
                reason=limit_note,
                status_artifact=self.store.put_file(run_id=workspace.run_id, name="status",
                    source=output / "status", kind=ArtifactKind.FORMAL),
                log_artifact=logs[0], engine_log_artifacts=logs, trace_artifacts=traces,
                assertion_count=counts["assertions"], cover_count=counts["covers"],
                assertion_check_artifact=count_ref,
                archive_artifact=archive_ref, execution_artifact=execution_ref,
                input_artifacts=tuple(inputs),
            )
            return self._save(report, workspace)

    def _save(self, report: FormalReport, workspace: RunWorkspace) -> FormalReport:
        with (workspace.path / "report.json").open("x", encoding="utf-8") as stream:
            json.dump(report.model_dump(mode="json"), stream, ensure_ascii=False, indent=2)
        self.store.put_json(run_id=workspace.run_id, name="report",
                            payload=report.model_dump(mode="json"), kind=ArtifactKind.FORMAL)
        return report
