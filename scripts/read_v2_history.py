"""旧 v2 历史归档只读 CLI；只提供 report、artifact 与 export 读取能力。

用法示例::

    python -m scripts.read_v2_history report \
        --tenant org --project prj --workspace ws --owner user:alice --run-id legacy

历史 scope 必须由调用方显式提供，CLI 不会从 run_id、设计绑定或当前目录推断。
二进制输出使用排他创建，避免无意覆盖已有文件。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from app.api.v3.config import EnterpriseSettings
from app.api.v3.legacy_history import ArchivedV2Read
from app.errors import ArtifactNotFoundError, ChipDesignError, ConfigurationError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.run_store import ArchivedV2Run, ArchivedV2RunStore
from app.security.scope import SUBJECT_PATTERN, ResourceScope

_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@dataclass(frozen=True)
class HistoryReader:
    archives: ArchivedV2RunStore
    artifacts: ArchivedV2Read
    scope: ResourceScope


def _owner(value: str) -> str:
    candidate = value.strip()
    if SUBJECT_PATTERN.fullmatch(candidate) is None:
        raise argparse.ArgumentTypeError("owner 必须是 user:/service: 形式的主体标识")
    return candidate


def _run_id(value: str) -> str:
    if _RUN_ID.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("run_id 只能包含字母、数字、点、下划线和连字符，且不超过 128 字符")
    return value


def _version(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("version 必须是正整数") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("version 必须是正整数")
    return parsed


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--tenant", required=True, help="显式历史映射所属团队")
    parser.add_argument("--project", required=True, help="显式历史映射所属项目")
    parser.add_argument("--workspace", required=True, help="显式历史映射所属工作区")
    parser.add_argument("--owner", required=True, type=_owner, help="显式历史映射所属主体")
    parser.add_argument("--run-id", required=True, type=_run_id, help="旧 v2 run_id")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="只读查询旧 v2 历史归档，不提供执行能力")
    commands = parser.add_subparsers(dest="command", required=True)

    report = commands.add_parser("report", help="输出过滤私有证据后的公开报告 JSON")
    _common(report)

    artifact = commands.add_parser("artifact", help="下载唯一公开固定版本 Artifact")
    _common(artifact)
    artifact.add_argument("--name", required=True, help="Artifact 名称")
    artifact.add_argument("--version", type=_version, help="固定版本；多版本共存时必须指定")
    artifact.add_argument("--output", required=True, type=Path, help="输出文件；已存在时拒绝覆盖")

    export = commands.add_parser("export", help="下载已归档且通过身份校验的原始 ZIP")
    _common(export)
    export.add_argument("--version", type=_version, help="固定 ZIP 版本；多版本共存时必须指定")
    export.add_argument("--output", required=True, type=Path, help="输出文件；已存在时拒绝覆盖")
    return parser


def _reader(args: argparse.Namespace) -> HistoryReader:
    settings = EnterpriseSettings.from_env()
    platform = PlatformSettings.from_env()
    if platform is None:
        raise ConfigurationError("未配置平台数据库，无法解析显式历史 scope 映射")
    database = PlatformDatabase(platform)
    database.ensure_schema()
    artifacts = settings.storage.build_store(settings.artifacts_root)
    scope = ResourceScope.workspace_scope(args.tenant, args.project, args.workspace, args.owner)
    return HistoryReader(ArchivedV2RunStore(database), ArchivedV2Read(artifacts), scope)


def _archive(reader: HistoryReader, run_id: str) -> ArchivedV2Run:
    archive = reader.archives.get(scope=reader.scope, run_id=run_id)
    if archive is None:
        raise ResourceNotFoundError("显式历史 scope 映射中没有该 Run")
    return archive


def _write_exclusive(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        reader = _reader(args)
        archive = _archive(reader, args.run_id)
        if args.command == "report":
            evidence = reader.artifacts.evidence(archive)
            if evidence is None:
                raise ArtifactNotFoundError("该 Run 没有可读的历史报告")
            json.dump(evidence.public_report(), sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
            sys.stdout.write("\n")
            return 0
        if args.command == "artifact":
            ref, raw = reader.artifacts.download(archive, name=args.name, version=args.version)
            _write_exclusive(args.output.expanduser(), raw)
            print(f"已写入 {args.output}（{ref.filename}，version={ref.version}，bytes={len(raw)}）")
            return 0
        ref, raw, package = reader.artifacts.export(archive, version=args.version)
        _write_exclusive(args.output.expanduser(), raw)
        print(f"已写入 {args.output}（{ref.filename}，version={ref.version}，package={package}，bytes={len(raw)}）")
        return 0
    except ChipDesignError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 2
    except FileExistsError:
        print("输出文件已存在；为免覆盖证据，CLI 不会替换已有文件", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"输出失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
