"""工具包镜像的上游发行包锁与确定性构建上下文。

这个模块只做三件事：

* 校验锁定文件：基础镜像带 digest、每个上游包带真实 https 地址与 sha256、
  版本清单键固定且取值不能是 ``latest`` 之类占位；
* 由校验过的锁机械生成构建上下文（``install.sh`` / ``probe_versions.py`` /
  ``versions.expected.json`` / ``manifest.sha256``），不接受任何自由文本命令；
* 用同一套规范化规则比对容器内真实版本输出，并给出
  ``EDA_TOOLS_MANIFEST_SHA256``。

它不下载、不构建、不启动工具：下载发生在 ``docker build`` 内（``curl`` +
``sha256sum -c``），比对由调用方显式执行。没有锁文件就什么都不产出。

与 ``docker/Dockerfile`` 的关系：那个文件拿 ``/opt/eda-tools/versions.json``
的哈希当输入；两边的版本命令表必须同源，见 :data:`VERSION_COMMANDS`。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.errors import ArtifactIntegrityError, ConfigurationError

#: 锁文件 schema 版本；结构变更必须升版本，不静默兼容旧字段。
SCHEMA_VERSION = 1
#: 锁文件读取上限：手工维护的清单不该有这么大的体积。
MAX_LOCK_BYTES = 1024 * 1024
#: versions.json 读取上限。
MAX_VERSIONS_BYTES = 1024 * 1024

#: 工具包必须自报版本的七项；与 ``docker/Dockerfile`` 的构建期自检一致。
VERSION_TOOLS: tuple[str, ...] = (
    "yosys", "sby", "z3", "slang", "openroad", "klayout", "netlistsvg",
)
#: 固定版本命令；锁文件不能注入自己的命令表。
#: slang（sv-elab）自 Yosys v0.67 起静态内置在 yosys 里，镜像内既没有独立的 ``slang``
#: 可执行文件也没有 ``slang.so``（2026-12-13 在 cda-eda:formal 内实测），因此它的构建身份
#: 就是 yosys 的构建行；前端是否真的可用由下面的 CAPABILITY_PROBES 单独卡。
VERSION_COMMANDS: dict[str, tuple[str, ...]] = {
    "yosys": ("yosys", "-V"),
    "sby": ("sby", "--version"),
    "z3": ("z3", "--version"),
    "slang": ("yosys", "-V"),
    "openroad": ("openroad", "-version"),
    "klayout": ("klayout", "-v"),
    "netlistsvg": ("node", "-p", 'require("netlistsvg/package.json").version'),
}

#: 能力探测：命令退出码必须为 0，输出必须包含 required 且不含 forbidden 片段。
#: 内置形态的 ``help read_slang`` 是 448 行帮助文本，不能当成版本值写进锁，
#: 所以只做可用性判定，不进 versions.json。
CAPABILITY_PROBES: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "slang": (
        ("yosys", "-Q", "-T", "-p", "help read_slang"),
        ("read_slang",),
        ("No such command",),
    ),
}

_BASE_IMAGE = r"^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$"
#: 只接受不需要引号转义的字符；拒绝引号、反引号、分号、管道与空白。
_URL_CHARS = r"^https://[A-Za-z0-9._~:/?&=%-]+$"
_TARBALL_SUFFIXES: tuple[str, ...] = (".tar.gz", ".tgz", ".tar.xz", ".txz")
_PLACEHOLDER_VERSIONS = frozenset({"latest", "unknown", "n/a", "none", "tbd"})
_PACKAGE_NAME = r"^[a-z0-9][a-z0-9_.+-]*$"
_PACKAGE_VERSION = r"^[A-Za-z0-9][A-Za-z0-9._+~-]*$"
_SHA256 = r"^[0-9a-f]{64}$"


def _check_version_value(name: str, value: str) -> str:
    if not value.strip():
        raise ValueError(f"版本清单 {name} 为空")
    if value != value.strip():
        raise ValueError(f"版本清单 {name} 不能带首尾空白")
    if len(value) > 2000:
        raise ValueError(f"版本清单 {name} 超过 2000 字符")
    if any(ord(char) < 32 for char in value):
        raise ValueError(f"版本清单 {name} 含控制字符")
    if value.lower() in _PLACEHOLDER_VERSIONS:
        raise ValueError(f"版本清单 {name} 是占位值，不能当成实测输出")
    return value


class ToolPackage(BaseModel):
    """一个上游 Linux 发行包：来源、摘要与安装方式都显式固定。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=_PACKAGE_NAME, max_length=64)
    version: str = Field(pattern=_PACKAGE_VERSION, max_length=64)
    kind: Literal["deb", "tarball"]
    url: str = Field(min_length=8, max_length=2048)
    sha256: str = Field(pattern=_SHA256)
    #: 只对 tarball 有意义；deb 必须是 0，避免"装错层级"被静默接受。
    strip_components: int = Field(default=0, ge=0, le=3, strict=True)

    @field_validator("url")
    @classmethod
    def https_without_quotes(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("上游包地址必须是 https")
        if not re.fullmatch(_URL_CHARS, value):
            raise ValueError("上游包地址含不接受的字符（引号、空白、分号、管道等）")
        lowered = value.lower()
        if lowered.endswith(".deb"):
            return value
        if not lowered.endswith(_TARBALL_SUFFIXES):
            raise ValueError("上游包地址必须是 .deb 或受支持的 tarball")
        return value

    @field_validator("sha256")
    @classmethod
    def not_zero_placeholder(cls, value: str) -> str:
        if value == "0" * 64:
            raise ValueError("sha256 不能是全零占位；必须来自真实上游包")
        return value

    @model_validator(mode="after")
    def kind_matches_suffix(self) -> ToolPackage:
        lowered = self.url.lower()
        if self.kind == "deb" and not lowered.endswith(".deb"):
            raise ValueError("kind=deb 的地址必须以 .deb 结尾")
        if self.kind == "tarball" and lowered.endswith(".deb"):
            raise ValueError("kind=tarball 的地址不能是 .deb")
        if self.kind == "deb" and self.strip_components:
            raise ValueError("deb 包不接受 strip_components")
        return self

    @property
    def filename(self) -> str:
        """构建期落盘名：由 name/version 生成，不沿用远端文件名。"""
        suffix = ".deb" if self.kind == "deb" else _tarball_suffix(self.url)
        return f"{self.name}_{self.version}{suffix}"


def _tarball_suffix(url: str) -> str:
    lowered = url.lower()
    for suffix in _TARBALL_SUFFIXES:
        if lowered.endswith(suffix):
            return suffix
    raise ConfigurationError("tarball 地址没有受支持的扩展名", url=url)


class ToolchainLock(BaseModel):
    """工具包镜像的唯一构建输入；缺一项就不产出构建上下文。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = SCHEMA_VERSION
    platform: Literal["linux/amd64"] = "linux/amd64"
    base_image: str = Field(pattern=_BASE_IMAGE, max_length=512)
    packages: tuple[ToolPackage, ...] = Field(min_length=1, max_length=128)
    #: 工具 → 提供它的包名；保证七个工具都真有来源，而不是构建后才暴露缺件。
    provides: dict[str, tuple[str, ...]]
    versions: dict[str, str]
    notes: str = Field(default="", max_length=2000)

    @field_validator("base_image")
    @classmethod
    def not_latest(cls, value: str) -> str:
        if ":latest@" in value:
            raise ValueError("基础镜像不能用 latest 标签")
        return value

    @model_validator(mode="after")
    def consistent(self) -> ToolchainLock:
        names = [package.name for package in self.packages]
        if len(names) != len(set(names)):
            raise ValueError("上游包名不能重复")
        if set(self.provides) != set(VERSION_TOOLS):
            missing = sorted(set(VERSION_TOOLS) - set(self.provides))
            extra = sorted(set(self.provides) - set(VERSION_TOOLS))
            raise ValueError(f"provides 必须恰好覆盖七项工具：missing={missing} extra={extra}")
        known = set(names)
        for tool, owners in self.provides.items():
            if not owners:
                raise ValueError(f"provides.{tool} 不能为空")
            if len(owners) != len(set(owners)):
                raise ValueError(f"provides.{tool} 包名不能重复")
            unknown = sorted(set(owners) - known)
            if unknown:
                raise ValueError(f"provides.{tool} 引用了未登记的包：{unknown}")
        if set(self.versions) != set(VERSION_TOOLS):
            missing = sorted(set(VERSION_TOOLS) - set(self.versions))
            extra = sorted(set(self.versions) - set(VERSION_TOOLS))
            raise ValueError(f"版本清单键必须恰好是七项工具：missing={missing} extra={extra}")
        for name in VERSION_TOOLS:
            _check_version_value(name, self.versions[name])
        return self


def canonical_versions(versions: Mapping[str, str]) -> bytes:
    """规范化 JSON：排序键、紧凑分隔符、末尾单个换行。

    容器内 ``probe_versions.py`` 用同一规则写文件，所以两侧哈希可以直接比。
    """
    payload = json.dumps(
        dict(versions), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return (payload + "\n").encode("utf-8")


def manifest_sha256(versions: Mapping[str, str]) -> str:
    """``versions.json`` 的预期 sha256；``docker_build.sh`` 要的就是这个值。"""
    return hashlib.sha256(canonical_versions(versions)).hexdigest()


def compare_versions(
    expected: Mapping[str, str], actual: Mapping[str, str]
) -> None:
    """逐项比较真实版本输出；任何偏差都拒绝，不截断成"大致可用"。"""
    missing = sorted(set(VERSION_TOOLS) - set(actual))
    extra = sorted(set(actual) - set(VERSION_TOOLS))
    if missing or extra:
        raise ConfigurationError(
            "工具包版本清单键不完整", missing=missing, extra=extra
        )
    absent = sorted(set(VERSION_TOOLS) - set(expected))
    if absent:
        raise ConfigurationError("锁定清单缺少工具版本期望值", tools=absent)
    drift = [
        name
        for name in VERSION_TOOLS
        if expected[name].strip() != str(actual[name]).strip()
    ]
    if drift:
        raise ConfigurationError(
            "工具实际版本与锁定清单不一致", tools=drift,
            expected={name: expected[name] for name in drift},
            actual={name: str(actual[name]) for name in drift},
        )


def _read_limited(path: Path, *, limit: int, label: str) -> bytes:
    if path.is_symlink():
        raise ConfigurationError(f"{label} 不允许链接", path=str(path))
    if not path.is_file():
        if label == "工具包锁":
            raise ConfigurationError(
                "工具包锁不存在；先用 docker/tools/toolchain.lock.example.json "
                "生成真实锁文件", path=str(path),
            )
        raise ConfigurationError(f"{label} 不存在", path=str(path))
    size = path.stat().st_size
    if not 0 < size <= limit:
        raise ConfigurationError(f"{label} 体积不在 (0, {limit}] 内", path=str(path))
    return path.read_bytes()


def load_toolchain_lock(path: Path) -> ToolchainLock:
    """严格读取锁文件；结构不符即用法错误，不尝试补默认值。"""
    data = _read_limited(path, limit=MAX_LOCK_BYTES, label="工具包锁")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ConfigurationError("工具包锁不是 UTF-8 JSON", path=str(path)) from exc
    try:
        return ToolchainLock.model_validate(payload)
    except ValidationError as exc:
        raise ConfigurationError(
            "工具包锁未通过结构校验", path=str(path), errors=exc.error_count()
        ) from exc


def render_install_script(lock: ToolchainLock) -> str:
    """生成 ``install.sh``：只下载、校验摘要、按 kind 安装，没有其它分支。"""
    lines = [
        "#!/bin/sh",
        "# 由 app/tools/eda/bundle.py 从工具包锁生成；不要手改。",
        "set -eu",
        "export DEBIAN_FRONTEND=noninteractive",
        "PKG=/tmp/toolchain/pkg",
        'install -d -m 0755 /opt/eda-tools/bin /opt/eda-tools/lib "$PKG"',
        "",
        "fetch() {",
        '  name="$1"; url="$2"; digest="$3"; file="$4"',
        '  echo "==> 获取 $name"',
        '  curl -fsSL --retry 3 --retry-all-errors --retry-delay 2 -o "$PKG/$file" "$url"',
        '  printf "%s  %s\\n" "$digest" "$PKG/$file" | sha256sum -c -',
        "}",
        "",
    ]
    for package in lock.packages:
        lines.append(
            f"fetch '{package.name}' '{package.url}' '{package.sha256}' "
            f"'{package.filename}'"
        )
        if package.kind == "deb":
            lines.append(f'dpkg -i "$PKG/{package.filename}"')
        else:
            flag = "-xJf" if package.filename.endswith((".tar.xz", ".txz")) else "-xzf"
            strip = f" --strip-components={package.strip_components}"
            lines.append(
                f'tar {flag} "$PKG/{package.filename}" -C /opt/eda-tools{strip}'
            )
        lines.append("")
    lines.extend([
        "install -d -m 0755 /opt/eda-tools",
        "chmod -R a+rX /opt/eda-tools",
        "",
    ])
    return "\n".join(lines)


def render_probe_script() -> str:
    """生成 ``probe_versions.py``：固定命令表，任何失败都让构建失败。"""
    commands = json.dumps(
        {name: list(argv) for name, argv in VERSION_COMMANDS.items()},
        ensure_ascii=False,
        sort_keys=True,
        indent=4,
    )
    capabilities = json.dumps(
        {name: [list(argv), list(required), list(forbidden)]
         for name, (argv, required, forbidden) in CAPABILITY_PROBES.items()},
        ensure_ascii=False,
        sort_keys=True,
        indent=4,
    )
    return f'''#!/usr/bin/env python3
"""由 app/tools/eda/bundle.py 生成；只运行固定版本命令并写 versions.json。"""
import json
import subprocess
import sys

COMMANDS = {commands}
CAPABILITIES = {capabilities}


def main() -> int:
    results = {{}}
    for name, argv in COMMANDS.items():
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, check=True, timeout=60
            )
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"INFRA_FAULT: {{name}} 无法取得版本：{{exc}}", file=sys.stderr)
            return 1
        text = (proc.stdout + proc.stderr).strip()
        if not text:
            print(f"INFRA_FAULT: {{name}} 没有版本输出", file=sys.stderr)
            return 1
        results[name] = text
    for name, (argv, required, forbidden) in CAPABILITIES.items():
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"INFRA_FAULT: {{name}} 能力探测无法执行：{{exc}}", file=sys.stderr)
            return 1
        text = proc.stdout + proc.stderr
        if (proc.returncode != 0 or not all(frag in text for frag in required)
                or any(frag in text for frag in forbidden)):
            print(f"INFRA_FAULT: {{name}} 前端不可用", file=sys.stderr)
            return 1
    with open("/opt/eda-tools/versions.json", "w", encoding="utf-8") as stream:
        json.dump(
            results, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        stream.write("\\n")
    return 0


raise SystemExit(main())
'''


def _write_exclusive(path: Path, data: bytes, *, mode: int | None = None) -> None:
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ArtifactIntegrityError(
                "构建上下文文件已存在且内容不同，拒绝覆盖", path=str(path)
            ) from None
        return
    if mode is not None:
        path.chmod(mode)


def prepare_build_context(lock: ToolchainLock, directory: Path) -> dict[str, str]:
    """写出构建上下文；可重复执行，内容不一致就拒绝覆盖。"""
    directory.mkdir(parents=True, exist_ok=True)
    expected = canonical_versions(lock.versions)
    digest = manifest_sha256(lock.versions)
    _write_exclusive(directory / "install.sh", render_install_script(lock).encode(), mode=0o755)
    _write_exclusive(
        directory / "probe_versions.py", render_probe_script().encode(), mode=0o755
    )
    _write_exclusive(directory / "versions.expected.json", expected)
    _write_exclusive(directory / "manifest.sha256", (digest + "\n").encode())
    return {
        "BASE_IMAGE": lock.base_image,
        "MANIFEST_SHA256": digest,
    }


def verify_versions_file(lock: ToolchainLock, path: Path) -> str:
    """比对容器导出的 ``versions.json``，返回可写入 ``EDA_TOOLS_MANIFEST_SHA256`` 的哈希。"""
    data = _read_limited(path, limit=MAX_VERSIONS_BYTES, label="工具包版本清单")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ConfigurationError("工具包版本清单不是 UTF-8 JSON", path=str(path)) from exc
    if not isinstance(payload, dict) or not all(
        isinstance(value, str) for value in payload.values()
    ):
        raise ConfigurationError("工具包版本清单必须是 字符串到字符串 的对象", path=str(path))
    actual = {str(key): value for key, value in payload.items()}
    compare_versions(lock.versions, actual)
    return manifest_sha256(actual)


def _emit_args(lock: ToolchainLock) -> None:
    for key, value in prepare_args(lock).items():
        print(f"{key}={value}")


def prepare_args(lock: ToolchainLock) -> dict[str, str]:
    """构建脚本消费的两个值；先校验再输出，不夹带其它文本。"""
    return {
        "BASE_IMAGE": lock.base_image,
        "MANIFEST_SHA256": manifest_sha256(lock.versions),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.tools.eda.bundle",
        description="工具包锁校验与构建上下文生成（不下载、不构建）",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="只校验锁并输出 BASE_IMAGE / MANIFEST_SHA256")
    check.add_argument("--lock", required=True, type=Path)
    prepare = sub.add_parser("prepare", help="写出 install.sh / probe / 期望版本清单")
    prepare.add_argument("--lock", required=True, type=Path)
    prepare.add_argument("--out", required=True, type=Path)
    verify = sub.add_parser("verify", help="比对容器导出的 versions.json")
    verify.add_argument("--lock", required=True, type=Path)
    verify.add_argument("--versions", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        lock = load_toolchain_lock(args.lock)
        if args.command == "check":
            _emit_args(lock)
        elif args.command == "prepare":
            prepare_build_context(lock, args.out)
            _emit_args(lock)
        else:
            digest = verify_versions_file(lock, args.versions)
            print(f"MANIFEST_SHA256={digest}")
    except (ConfigurationError, ArtifactIntegrityError) as exc:
        print(f"用法错误：{exc.message}", file=sys.stderr)
        for key, value in sorted(exc.context.items()):
            print(f"  {key}={value}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
