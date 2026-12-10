"""完整工程的精确行级补丁；纯校验后返回新候选，不写盘，不改冻结 E1.7。"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from pydantic import Field, model_validator

from app.agent.patches import ContractSettings
from app.agent.v2.bundle_contract import check_bundle_interface, module_interfaces, module_owners
from app.errors import ChipDesignError, DesignGenerationError
from app.models.rtl_bundle import BundleTextInput, RTLBundle, SourceText, logical_path
from app.models.specification import DesignSpec
from app.models.workflow_contracts import FrozenModel, Sha256, content_digest


class BundleHunk(FrozenModel):
    start_line: int = Field(ge=1, strict=True)
    old_lines: tuple[str, ...] = Field(min_length=1, max_length=512)
    new_lines: tuple[str, ...] = Field(max_length=512)

    @model_validator(mode="after")
    def individual_lines(self) -> Self:
        if any("\n" in line or "\r" in line for line in (*self.old_lines, *self.new_lines)):
            raise ValueError("每条 hunk 内容必须是独立无换行字符的行")
        if self.old_lines == self.new_lines:
            raise ValueError("补丁必须产生真实修改")
        return self


class BundleFilePatch(FrozenModel):
    path: str = Field(min_length=1, max_length=160)
    base_checksum: Sha256
    hunks: tuple[BundleHunk, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def safe_path(self) -> Self:
        logical_path(self.path)
        if not self.path.endswith((".sv", ".v")):
            raise ValueError("首版补丁只允许已有 .sv/.v source")
        return self


class BundlePatch(FrozenModel):
    schema_version: int = Field(default=1, ge=1, le=1, strict=True)
    base_bundle_digest: Sha256
    files: tuple[BundleFilePatch, ...] = Field(min_length=1, max_length=32)
    rationale: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def unique_files(self) -> Self:
        if len({item.path.casefold() for item in self.files}) != len(self.files):
            raise ValueError("每个逻辑文件只能有一组补丁")
        return self


@dataclass(frozen=True)
class BundlePatchApplication:
    candidate: BundleTextInput
    changed_lines: int
    hunks: int


def redact_bundle_sources(texts: Mapping[str, str]) -> tuple[dict[str, str], dict[str, frozenset[int]]]:
    """移除含缺陷提示的整段注释但保持原行号；这些行禁止作为补丁目标。"""
    pattern = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
    sanitized: dict[str, str] = {}
    protected: dict[str, frozenset[int]] = {}
    for path, source in texts.items():
        lines: set[int] = set()

        # 显式绑定循环变量：mask 只在本轮迭代内使用，绑定后不再依赖闭包的迟绑定。
        def mask(
            match: re.Match[str], *, source: str = source, lines: set[int] = lines
        ) -> str:
            value = match.group()
            if value.startswith('"') or not re.search(r"BUG|缺陷|故意|FIXME|XXX", value, re.I):
                return value
            first = source.count("\n", 0, match.start()) + 1
            lines.update(range(first, first + value.count("\n") + 1))
            return "".join(c if c in "\r\n" else " " for c in value)

        sanitized[path] = pattern.sub(mask, source)
        protected[path] = frozenset(lines)
    return sanitized, protected


def apply_bundle_patch(*, bundle: RTLBundle, texts: Mapping[str, str], patch: BundlePatch,
                       spec: DesignSpec, contract: ContractSettings) -> BundlePatchApplication:
    """校验全部路径/旧内容/预算/跨文件接口后一次性产出；失败不产生部分候选。"""
    if patch.base_bundle_digest != bundle.digest:
        raise DesignGenerationError("工程补丁基准身份不匹配", rejection="BUNDLE_BASE_MISMATCH")
    files = {item.path: item for item in bundle.files}
    if set(texts) != set(files):
        raise DesignGenerationError("工程补丁缺少完整 source/header 内容", rejection="BUNDLE_INCOMPLETE")
    for path, item in files.items():
        if content_digest(texts[path].encode("utf-8")) != item.artifact.checksum:
            raise DesignGenerationError("工程文件字节与基准 checksum 不符", rejection="FILE_BASE_MISMATCH", path=path)
    candidate = dict(texts)
    total = sum(len(texts[item.path].splitlines()) for item in bundle.files if item.role == "source")
    changed = 0
    hunk_count = sum(len(item.hunks) for item in patch.files)
    if contract.max_hunks is not None and hunk_count > contract.max_hunks:
        raise DesignGenerationError("工程补丁超过 hunk 预算", rejection="PATCH_BUDGET")
    before = module_interfaces(texts, bundle)
    owners = module_owners(texts, bundle)
    _, protected = redact_bundle_sources(texts)
    for file_patch in patch.files:
        item = files.get(file_patch.path)
        if item is None or item.role != "source" or file_patch.base_checksum != item.artifact.checksum:
            raise DesignGenerationError(
                "补丁不能新增文件、编辑 header 或替换旧 checksum",
                rejection="FILE_NOT_ALLOWED",
                path=file_patch.path,
            )
        source = texts[item.path]
        lines = source.splitlines(keepends=True)
        raw_lines = source.splitlines()
        end = 0
        for hunk in sorted(file_patch.hunks, key=lambda part: part.start_line):
            start = hunk.start_line - 1
            stop = start + len(hunk.old_lines)
            if protected[item.path].intersection(range(start + 1, stop + 1)):
                raise DesignGenerationError("补丁不得跨越脱敏注释行", rejection="REDACTED_BOUNDARY", path=item.path)
            if start < end or stop > len(lines) or tuple(raw_lines[start:stop]) != hunk.old_lines:
                raise DesignGenerationError(
                    "补丁行重叠、越界或旧内容不精确匹配",
                    rejection="HUNK_MISMATCH",
                    path=item.path,
                )
            end = stop
            changed += max(len(hunk.old_lines), len(hunk.new_lines))
        newline = "\r\n" if "\r\n" in source else "\n"
        for hunk in sorted(file_patch.hunks, key=lambda part: part.start_line, reverse=True):
            start = hunk.start_line - 1
            stop = start + len(hunk.old_lines)
            replacement = [line + newline for line in hunk.new_lines]
            if stop == len(lines) and not source.endswith(("\n", "\r")) and replacement:
                replacement[-1] = replacement[-1].removesuffix(newline)
            lines[start:stop] = replacement
        candidate[item.path] = "".join(lines)
        if re.search(r"\b(?:TODO|FIXME|TBD)\b|\.\.\.", candidate[item.path], re.I):
            raise DesignGenerationError("补丁候选包含占位内容", rejection="PLACEHOLDER")
    if total <= 0 or changed / total > contract.max_edit_ratio or changed > contract.max_abs_changed_lines:
        raise DesignGenerationError("工程补丁超过行数或比例预算", rejection="PATCH_BUDGET")
    # 所有模块的端口、参数默认值及所属文件均保持；不能以顶层相同掩盖子模块接口漂移。
    after = module_interfaces(candidate, bundle)
    if before != after or owners != module_owners(candidate, bundle):
        raise DesignGenerationError("工程补丁改变顶层或跨文件模块接口/身份", rejection="INTERFACE_CHANGED")
    try:
        result = BundleTextInput(top=bundle.top, entry_file=bundle.entry_file,
            include_dirs=bundle.include_dirs, parameters=bundle.parameters,
            files=tuple(SourceText(path=item.path, role=item.role, text=candidate[item.path]) for item in bundle.files))
        from app.tools.eda.rtl_bundle import validate_includes
        validate_includes(candidate, result.include_dirs)
        check_bundle_interface(candidate, result, spec)
    except (ChipDesignError, ValueError) as exc:
        raise DesignGenerationError("工程补丁未通过完整依赖及接口校验", rejection="BUNDLE_INVALID") from exc
    return BundlePatchApplication(candidate=result, changed_lines=changed, hunks=hunk_count)
