"""运行时环境解析（EDA 前缀、PATH 组合、项目 .env 加载）。

红线 7：不硬编码厂商安装路径。EDA 前缀只从环境变量读取，
默认值 ``~/.local/eda`` 是本项目免 sudo 安装脚本自己创建的用户级目录，
不是任何厂商的安装路径。
"""

from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping
from pathlib import Path

#: 覆盖 EDA 前缀的环境变量（由 scripts/bootstrap_eda.sh 创建的 conda 环境）
EDA_PREFIX_ENV = "CHIPDESIGN_EDA_PREFIX"
DEFAULT_EDA_PREFIX = Path.home() / ".local" / "eda"

#: 项目级配置文件；已被 .gitignore 忽略，绝不允许入库（红线 7）
ENV_FILE_NAME = ".env"
#: 覆盖 .env 路径；显式设为空字符串表示不加载（测试/CI 用来隔离本机凭据）
ENV_FILE_ENV = "CHIPDESIGN_ENV_FILE"


def env_file_path(default: Path | str) -> Path | None:
    """解析 .env 位置：未设置用默认路径，设为空字符串则不加载（返回 None）。"""
    raw = os.environ.get(ENV_FILE_ENV)
    if raw is None:
        return Path(default)
    raw = raw.strip()
    return Path(raw).expanduser() if raw else None


def load_env_file(
    path: Path | str,
    *,
    env: MutableMapping[str, str] | None = None,
    override: bool = False,
) -> list[str]:
    """把 ``KEY=VALUE`` 文件读进环境变量，返回**实际写入的键名**（不返回值）。

    规则刻意保守：

    * 只认 ``KEY=VALUE``；空行与 ``#`` 注释跳过，允许 ``export `` 前缀；
    * 值两端的成对单/双引号被去掉；值本身允许为空（等同于未设置）；
    * 默认**不覆盖**已存在的环境变量：命令行 > ``.env``，便于临时切模式；
    * 文件不存在、不可读或某行格式非法一律忽略，不抛异常——配置缺失交给
      ``probe_llm_configuration`` 报 ``NOT_CONFIGURED``，不在这里猜；
    * 全程不打印值（红线 7）。
    """
    mapping: MutableMapping[str, str] = os.environ if env is None else env
    applied: list[str] = []
    try:
        # utf-8-sig：Windows 编辑器（含 PowerShell 5.1 的 -Encoding utf8）常带 BOM，
        # 不消化掉的话首行的键会变成 "\ufeffKEY"，整行被当成非法配置丢弃。
        raw = Path(path).expanduser().read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return applied
    for line in raw.splitlines():
        text = line.lstrip("\ufeff").strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        if text.startswith("export "):
            text = text[len("export ") :].lstrip()
        key, _, value = text.partition("=")
        key = key.strip()
        if not key or not (key[0].isalpha() or key[0] == "_"):
            continue
        if not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key in mapping and not override:
            continue
        mapping[key] = value
        applied.append(key)
    return applied


def eda_prefix() -> Path:
    """返回 EDA 环境前缀（verilator / cocotb / make / g++ 所在目录的上一级）。"""
    raw = os.environ.get(EDA_PREFIX_ENV)
    return Path(raw).expanduser() if raw else DEFAULT_EDA_PREFIX


def eda_bin() -> Path:
    return eda_prefix() / "bin"


def with_eda_on_path(base: Mapping[str, str]) -> dict[str, str]:
    """在 base 环境上把 EDA 的 bin 前置到 PATH（不改动系统 PATH）。"""
    env = dict(base)
    bin_dir = str(eda_bin())
    existing = env.get("PATH", "")
    parts = [part for part in existing.split(os.pathsep) if part and part != bin_dir]
    env["PATH"] = os.pathsep.join([bin_dir, *parts]) if parts else bin_dir
    return env


def eda_tool(name: str) -> Path | None:
    """返回 EDA 环境内的可执行文件路径；不存在返回 None（不猜）。"""
    candidate = eda_bin() / name
    return candidate if candidate.is_file() else None
