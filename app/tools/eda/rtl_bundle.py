"""确定性 RTL 工程暂存与静态 include 闭包；无工具探测或子进程。"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import (
    BundleFile,
    BundleTextInput,
    RTLBundle,
    SourceText,
    logical_path,
    text_bundle_digest,
)
from app.storage.artifact_store import ArtifactStore

_COMMENT_OR_STRING = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
_INCLUDE_OR_STRING = re.compile(r'"(?:\\.|[^"\\])*"|`include\b([^\n]*)')
_LITERAL = re.compile(r'^\s*"([^"\n]+)"\s*$')


def validate_includes(texts: Mapping[str, str], include_dirs: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """验证全部声明文件，包括当前未被编译的 header；不能从工程外补缺。"""
    graph: dict[str, tuple[str, ...]] = {}
    for name, text in texts.items():
        clean = _COMMENT_OR_STRING.sub(
            lambda match: match.group() if match.group().startswith('"') else
            "\n" * match.group().count("\n"), text,
        )
        targets: list[str] = []
        for match in _INCLUDE_OR_STRING.finditer(clean):
            if not match.group().startswith("`include"):
                continue
            literal = _LITERAL.fullmatch(match.group(1))
            if literal is None:
                raise ConfigurationError("动态include不在安全工程契约内", file=name)
            relative = literal.group(1)
            try:
                logical_path(relative)
            except ValueError as exc:
                raise ConfigurationError("include路径不安全", file=name) from exc
            roots = (str(PurePosixPath(name).parent), *include_dirs)
            candidates = tuple(dict.fromkeys(
                str(PurePosixPath(root) / relative) for root in roots
            ))
            found = tuple(path for path in candidates if path in texts)
            if len(found) != 1:
                raise ConfigurationError("include依赖缺失或存在歧义", file=name, include=relative)
            targets.append(found[0])
        graph[name] = tuple(targets)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str) -> None:
        if name in visiting:
            raise ConfigurationError("include循环不在当前工程契约内", file=name)
        if name in visited:
            return
        visiting.add(name)
        for target in graph[name]:
            visit(target)
        visiting.remove(name)
        visited.add(name)

    for name in graph:
        visit(name)
    return graph


def bundle_manifest_name(bundle: RTLBundle) -> str:
    return bundle.entry.name + "_bundle"


def store_bundle(store: ArtifactStore, run_id: str, source: BundleTextInput) -> RTLBundle:
    """先完整校验再创建候选产物；相同entry字节的不同工程具有不同名字。"""
    validate_includes({item.path: item.text for item in source.files}, source.include_dirs)
    payload = {
        "schema_version": 1, "top": source.top, "entry_file": source.entry_file,
        "include_dirs": list(source.include_dirs), "parameters": source.parameters,
        "files": [{"path": item.path, "role": item.role,
                   "checksum": "sha256:" + hashlib.sha256(item.text.encode("utf-8")).hexdigest(),
                   "size_bytes": len(item.text.encode("utf-8"))} for item in source.files],
    }
    key = text_bundle_digest(payload).split(":", 1)[1]
    files = tuple(BundleFile(
        path=item.path, role=item.role,
        artifact=store.put_text(
            run_id=run_id, name=f"rtl_bundle_{key}_{index}",
            text=item.text, kind=ArtifactKind.RTL,
            filename=PurePosixPath(item.path).name, media_type="text/x-systemverilog",
        ),
    ) for index, item in enumerate(source.files))
    bundle = RTLBundle(top=source.top, entry_file=source.entry_file, files=files,
                       include_dirs=source.include_dirs, parameters=source.parameters)
    store.put_json(run_id=run_id, name=bundle_manifest_name(bundle),
                   payload=bundle.model_dump(mode="json"), kind=ArtifactKind.REPORT,
                   filename="rtl_bundle.json")
    return bundle


def store_registered_bundle(store: ArtifactStore, run_id: str, *, root: Path,
                            top: str, entry: str, sources: tuple[str, ...],
                            parameters: dict[str, int]) -> RTLBundle:
    """仅供服务端登记资产使用，保持相对目录与显式 source 顺序。"""
    from app.models.workflow_contracts import read_repository_file, relative_file

    if not sources or entry not in sources or len(sources) != len(set(sources)):
        raise ConfigurationError("登记 Golden bundle 缺少 entry 或存在重复 source")
    parent = PurePosixPath(entry).parent
    files: list[SourceText] = []
    for source in sources:
        relative_file(source)
        try:
            path = PurePosixPath(source).relative_to(parent).as_posix()
            data = read_repository_file(root, source, limit=1024 * 1024)
            files.append(SourceText(path=path, text=data.decode("utf-8")))
        except (ValueError, UnicodeError) as exc:
            raise ConfigurationError("登记 Golden source 不在资产目录或不是 UTF-8", asset=source) from exc
    return store_bundle(store, run_id, BundleTextInput(
        top=top, entry_file=PurePosixPath(entry).relative_to(parent).as_posix(),
        files=tuple(files), include_dirs=(".",), parameters=parameters,
    ))


def read_bundle(store: ArtifactStore, bundle: RTLBundle) -> dict[str, str]:
    texts = {item.path: store.read_text(item.artifact) for item in bundle.files}
    validate_includes(texts, bundle.include_dirs)
    return texts


def copy_bundle(store: ArtifactStore, run_id: str, bundle: RTLBundle) -> RTLBundle:
    texts = read_bundle(store, bundle)
    return store_bundle(store, run_id, BundleTextInput(
        top=bundle.top, entry_file=bundle.entry_file, include_dirs=bundle.include_dirs,
        parameters=bundle.parameters,
        files=tuple(SourceText(path=item.path, role=item.role, text=texts[item.path])
                    for item in bundle.files),
    ))


@dataclass(frozen=True)
class MaterializedBundle:
    bundle: RTLBundle
    root: Path

    @property
    def entry(self) -> Path:
        return self.root / self.bundle.entry_file

    @property
    def sources(self) -> tuple[Path, ...]:
        return tuple(self.root / item.path for item in self.bundle.files if item.role == "source")

    @property
    def headers(self) -> tuple[Path, ...]:
        return tuple(self.root / item.path for item in self.bundle.files if item.role == "header")

    @property
    def include_dirs(self) -> tuple[Path, ...]:
        return tuple(self.root / path for path in self.bundle.include_dirs)


def compile_arguments(materialized: MaterializedBundle) -> tuple[str, ...]:
    """只生成登记参数、top和安全暂存路径；没有任意flag透传。"""
    bundle = materialized.bundle
    if set(bundle.parameters) - {"DATA_WIDTH", "DEPTH", "BIT_CYCLES"}:
        raise ConfigurationError("工程含未登记的编译参数")
    paths = (*materialized.sources, *materialized.include_dirs)
    for path in paths:
        if not re.fullmatch(r"[A-Za-z0-9._/:-]+", str(path)) or ".." in path.parts:
            raise ConfigurationError("编译路径不能安全表达", path=str(path))
    return (
        "--relative-includes", "--top-module", bundle.top,
        *(f"-I{path}" for path in materialized.include_dirs),
        *(f"-G{key}={value}" for key, value in sorted(bundle.parameters.items())),
        *(str(path) for path in materialized.sources),
    )


def materialize_bundle(store: ArtifactStore, directory: Path, bundle: RTLBundle) -> MaterializedBundle:
    texts = read_bundle(store, bundle)
    target = directory / bundle.digest.split(":", 1)[1]
    # 包括已存在祖先，拒绝经由链接落到用户工程或挂载范围之外。
    for path in (target, *target.parents):
        if path.is_symlink():
            raise ConfigurationError("工程暂存目录不得经过符号链接", path=str(path))
    target.mkdir(parents=True, exist_ok=True)
    for item in bundle.files:
        path = target / item.path
        for ancestor in (path, *path.parents):
            if ancestor.is_symlink():
                raise ConfigurationError("工程暂存路径含符号链接", path=str(ancestor))
        path.parent.mkdir(parents=True, exist_ok=True)
        data = texts[item.path].encode("utf-8")
        try:
            with path.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ArtifactIntegrityError("工程暂存内容冲突，拒绝覆盖", path=str(path)) from None
    return MaterializedBundle(bundle=bundle, root=target)
