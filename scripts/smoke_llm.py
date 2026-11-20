"""LLM 配置与来源冒烟（Phase 3.5 探测 + Phase 4 可选真实调用）。

默认**只做诚实探测**：

* 配置齐备 → 打印 ``OK`` 与来源标签，退出码 0；
* 缺模式/缺凭据/录制目录不存在 → 打印 ``NOT_CONFIGURED`` 与缺失项，退出码 2；
* ``LLM_MODE`` 取值非法 → 退出码 1；
* 加 ``--require-live`` 但当前不是 live → 退出码 3（回放不能冒充实时）。

加 ``--call`` 才真的调用一次模型（live/record 需要凭据与出网；replay 读录制）：
退出码 4 表示调用失败（端点不可达/返回错误），此时**不会**被当成通过。

凭据只检查"是否存在"，脚本不读取、不回显其值。用法：

    python scripts/smoke_llm.py
    python scripts/smoke_llm.py --json --require-live
    LLM_MODE=live ... python scripts/smoke_llm.py --call --require-live
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

if __package__ in (None, ""):  # 允许直接 python scripts/smoke_llm.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.llm_factory import build_llm  # noqa: E402
from app.agent.provenance import probe_llm_configuration  # noqa: E402
from app.errors import ChipDesignError  # noqa: E402
from app.models.enums import LLMMode  # noqa: E402
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_NOT_CONFIGURED = 2
EXIT_NOT_LIVE = 3
EXIT_CALL_FAILED = 4

SMOKE_PROMPT = "只输出两个字符 OK，不要任何其他内容。"


def main(argv: list[str] | None = None) -> int:
    # .env 已在 .gitignore 里；只打印键名，不打印值。CHIPDESIGN_ENV_FILE= 可禁用（测试隔离）
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)
    parser = argparse.ArgumentParser(description="LLM 配置冒烟（不发起网络请求）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结论")
    parser.add_argument(
        "--require-live",
        action="store_true",
        help="要求 LLM_MODE=live（回放/录制一律视为未达成）",
    )
    parser.add_argument(
        "--call",
        action="store_true",
        help="按当前模式真实调用一次（配置不齐或端点不可达均视为未通过）",
    )
    args = parser.parse_args(argv)

    probe = probe_llm_configuration(os.environ)
    if args.json:
        print(json.dumps(probe.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"status: {probe.status.value}")
        print(f"detail: {probe.describe()}")
        if probe.missing:
            print("missing: " + ", ".join(probe.missing))

    if probe.mode is None and not probe.missing:
        print("配置非法：LLM_MODE 只能是 live / record / replay")
        return EXIT_INVALID

    if not probe.usable:
        print("live 冒烟未执行：配置不完整时不得降级为 replay 冒充通过")
        return EXIT_NOT_CONFIGURED

    if args.require_live and probe.mode is not LLMMode.LIVE:
        print(f"live 冒烟未执行：当前 {probe.mode.value}，回放结果不算实时推理")
        return EXIT_NOT_LIVE

    print("结论：配置齐备（未加 --call，本脚本不发起网络调用）")
    if not args.call:
        return EXIT_OK

    return _call_once()


def _call_once() -> int:
    """真实调用一次；失败返回 4，不允许"连不上也算通过"。"""
    try:
        selection = build_llm(os.environ)
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2))
        return EXIT_NOT_CONFIGURED

    print(f"来源：{selection.describe()}")
    started = time.monotonic()
    try:
        text = selection.client.generate(prompt=SMOKE_PROMPT)
    except ChipDesignError as exc:
        elapsed = time.monotonic() - started
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2))
        print(f"调用失败（{elapsed:.2f}s）：不得当作通过")
        return EXIT_CALL_FAILED
    elapsed = time.monotonic() - started
    print(f"调用成功（{elapsed:.2f}s，返回 {len(text)} 字符）")
    print(f"返回前 120 字符：{text[:120]!r}")
    describe = getattr(selection.client, "describe", None)
    if callable(describe):
        print(describe())
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())