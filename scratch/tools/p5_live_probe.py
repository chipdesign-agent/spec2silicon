"""只读探测本机 LLM 凭据文件的非敏感字段，供 live 闭环脚本装配 env。

规则：绝不打日志/回显 LLM_API_KEY 的值（红线 7）；只用 load_env_file 读进本地
dict，不回写 os.environ；只输出键是否存在、脱敏后的 base host、model、mode。
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from app.runtime.env import load_env_file

CFG = Path.home() / ".config" / "chipdesign-agent"
FILES = ["env.qianwen", "env.qwen"]
SECRET_KEYS = {"LLM_API_KEY"}


def _host(url: str) -> str:
    try:
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}" if p.scheme else "(unset)"
    except Exception:  # noqa: BLE001
        return "(parse-error)"


def main() -> None:
    for name in FILES:
        path = CFG / name
        print(f"=== {name} exists={path.is_file()} ===")
        if not path.is_file():
            continue
        env: dict[str, str] = {}
        load_env_file(path, env=env, override=True)
        for key in sorted(env):
            if key in SECRET_KEYS:
                val = env[key]
                print(f"  {key}: present={bool(val.strip())} len={len(val.strip())}")
            elif key.endswith(("BASE_URL", "RECORD_DIR", "ALLOWED_HOSTS")):
                if key.endswith("BASE_URL"):
                    print(f"  {key}: {_host(env[key])}")
                else:
                    print(f"  {key}: {env[key]}")
            else:
                print(f"  {key}: {env[key]}")


if __name__ == "__main__":
    main()
