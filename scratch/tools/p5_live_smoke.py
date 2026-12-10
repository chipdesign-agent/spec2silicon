"""live 冒烟：只做一次真实 /chat/completions 调用，验证本机 Key + 端点 + 出站策略可用。

不回显凭据（build_llm 的 describe() 本身不含 key）；失败时打印异常类型与脱敏信息。
"""
from __future__ import annotations

import sys
from pathlib import Path

from app.agent.llm_factory import build_llm
from app.errors import LLMUnavailableError
from app.runtime.env import load_env_file

CFG = Path.home() / ".config" / "chipdesign-agent"
WHICH = sys.argv[1] if len(sys.argv) > 1 else "env.qwen"
# 可选覆盖 base_url 的兼容前缀（生产 HttpChatClient 会再追加 /chat/completions）。
BASE = sys.argv[2] if len(sys.argv) > 2 else None


def main() -> int:
    env: dict[str, str] = {}
    load_env_file(CFG / WHICH, env=env, override=True)
    env["LLM_MODE"] = "live"
    if BASE:
        env["LLM_BASE_URL"] = BASE
    try:
        sel = build_llm(env)
    except LLMUnavailableError as exc:
        print(f"BUILD_FAIL mode=live err={exc.message} status={exc.context.get('status')}")
        return 2
    print(f"built: mode={sel.mode.value} model={env.get('LLM_MODEL')} endpoint={getattr(sel.client, 'endpoint').describe()}")
    try:
        out = sel.client.generate(prompt='只回复一个 JSON：{"ok":true}', hint="")
    except LLMUnavailableError as exc:
        print(f"GENERATE_FAIL detail={exc.context.get('detail')} reason={exc.context.get('reason')} "
              f"status={exc.context.get('status')} msg={exc.message}")
        return 3
    print(f"GENERATE_OK len={len(out)} head={out[:160]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
