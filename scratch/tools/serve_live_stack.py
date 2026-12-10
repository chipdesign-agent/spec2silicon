"""启动「用户入口」实时栈：live v3(8001) + Legacy v2(8000)，复用 compose 存储与实时 test 库。

与隔离统一实例不同：这里连的是实时 `cda_test`（有 18 个历史 Run / 设计），统一执行链
不装配（test 不是 `cda_unified_scratch_*`），所以 v3 的 Runs/Results 走不到统一路由；
Legacy v2 提供历史运行、画布与导出。实时数据以只读为主；v2 启动会按既有行为把中断的
运行标 INTERRUPTED（这是 v2 服务自身的启动语义，不改写历史字节）。

用法（WSL）::

    /home/aw/.venvs/cda/bin/python scratch/tools/serve_live_stack.py

Ctrl-C 退出：只停这两个进程，不停 compose 存储、不删任何容器。
"""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _serve(app, port: int, servers: list, threads: list) -> None:
    import uvicorn

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", ws="none")
    server = uvicorn.Server(config)
    servers.append(server)
    thread = threading.Thread(target=server.run, daemon=True, name=f"live-{port}")
    thread.start()
    threads.append(thread)


def main() -> int:
    from app.observability.logging import configure_logging
    from app.runtime.env import load_env_file

    configure_logging()
    env = os.environ
    # 仓库 .env 提供存储后端与 test 凭据；load_env_file 不覆盖进程环境已有值。
    load_env_file(ROOT / ".env", env=env)
    # 实时验证固定用 test profile（main 缺设计表会 fail-closed）；无登录走隐式本地用户。
    env["CDA_MYSQL_PROFILE"] = "test"
    env["CDA_AUTH_MODE"] = "none"
    env["CDA_PLATFORM_LEGACY_API"] = "0"
    env.setdefault("EDA_DOCKER_IMAGE", "cda-eda:6.9")

    servers: list = []
    threads: list = []
    failures: dict[str, str] = {}

    # live v3：企业 API（统一链未配置 → overview/runs/results 不装配，属预期）。
    try:
        from app.api.v3.app import create_v3_app
        from app.api.v3.config import EnterpriseSettings

        settings = EnterpriseSettings.from_env()
        v3 = create_v3_app(settings=settings, bind_host="127.0.0.1")
        _serve(v3, 8001, servers, threads)
    except BaseException:
        failures["v3"] = traceback.format_exc()

    # Legacy v2：历史运行 / 画布 / 导出，读实时 cda_test。
    try:
        from app.api.v2.app import create_v2_app

        v2 = create_v2_app()
        _serve(v2, 8000, servers, threads)
    except BaseException:
        failures["v2"] = traceback.format_exc()

    deadline = time.monotonic() + 60
    while not all(getattr(s, "started", False) for s in servers):
        if time.monotonic() > deadline or not servers:
            break
        time.sleep(0.2)

    _say("=== 用户入口实时栈 ===")
    _say(f"  live v3 : http://127.0.0.1:8001/api/v3/health  ({'OK' if 'v3' not in failures else 'FAILED'})")
    _say(f"  v2      : http://127.0.0.1:8000/v2/health       ({'OK' if 'v2' not in failures else 'FAILED'})")
    _say("  边缘    : http://127.0.0.1:8080（另用 scratch/live-edge-start.sh 起）")
    for name, tb in failures.items():
        _say(f"--- {name} 启动失败 ---\n{tb}")
    if failures and not servers:
        return 1

    stopping = threading.Event()
    import signal

    def handle(_signum, _frame):
        stopping.set()

    signal.signal(signal.SIGINT, handle)
    signal.signal(signal.SIGTERM, handle)
    while not stopping.is_set():
        time.sleep(1.0)
    for s in servers:
        s.should_exit = True
    _say("实时栈已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
