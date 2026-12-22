"""P14/P15 浏览器验收驱动：真实受管种子 + 回环一次性会话票据。

只做两件事，刻意不复用 `p6e_seed_driver` 的造量循环（那要跑最多 30 轮真实容器 Run）：

1. 调 `mr_browser_seed.run`：真实受管容器跑出 FAILED 父 Run（原生 results.xml 取证）
   与一个停在 PROPOSED 的补丁提案，页面上因此有真实的设计 / Run / 结果 / 待审批；
2. 用仓库既有回环夹具 `add_scratch_session_bootstrap` 给隐式主体 `user:local-admin`
   签一次性会话票据，并后台按轮续签（夹具窗口 900 秒），供浏览器直接点开登录。

红线：票据只由既有夹具签发，不给产品路由加后门；不给抽屉/工作台造任何假数据——
Physical/3D 视图拿不到 orfs 产物正文时应当显示真实空态，这本身就是验收项。
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EDGE_PORT = 8100
#: 夹具窗口 900s，每轮多签几张、间隔小于窗口，走查期间不会中途失效。
TICKET_ROUNDS = 10
TICKET_EACH = 3
TICKET_INTERVAL_S = 480.0
OUT = ROOT / "scratch" / "p15_browser.json"


def _log(message: str) -> None:
    print(f"[p15] {message}", file=sys.stderr, flush=True)


def _sign_loop(app: Any, context: Any, api: str, landings: tuple[str, ...],
               stop: threading.Event) -> None:
    from scratch.unified_h_browser import add_scratch_session_bootstrap

    for round_no in range(TICKET_ROUNDS):
        if stop.is_set():
            return
        pairs = tuple(("local-admin", landings[round_no % len(landings)])
                      for _ in range(TICKET_EACH))
        add_scratch_session_bootstrap(app, context, api, pairs, issuer="local")
        _log(f"第 {round_no + 1}/{TICKET_ROUNDS} 轮票据已签发（每张仅能用一次，15 分钟内有效）")
        stop.wait(TICKET_INTERVAL_S)


def run(ctx: dict[str, Any]) -> int:
    from scratch.tools.mr_browser_seed import SEED_FILE, run as seed_run

    rc = seed_run(ctx)
    if rc != 0:
        _log(f"mr_browser_seed 退出码 {rc}，不再挂票据")
        return rc

    app = ctx.get("app")
    if app is None:
        _log("ctx 未带 app 对象，无法挂一次性会话票据")
        return 1
    from app.api.v3.deps import CONTEXT_ATTR
    from app.persistence.db_profiles import DatabaseProfile

    context = getattr(app.state, CONTEXT_ATTR)
    if context.database.settings.profile is not DatabaseProfile.SCRATCH:
        _log("不是 scratch 库，拒绝签发测试会话")
        return 1

    scope = tuple(ctx["scope"])
    base = f"http://127.0.0.1:{EDGE_PORT}/workspaces/{'/'.join(scope)}"
    seed = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    run_id = seed["parent_run_id"]
    design_id = seed["design_id"]
    landings = (
        f"{base}/designs",
        f"{base}/designs/{design_id}/overview",
        f"{base}/runs/{run_id}",
    )
    threading.Thread(target=_sign_loop, daemon=True, name="p15-tickets",
                     args=(app, context, ctx["api"], landings, threading.Event())).start()

    OUT.write_text(json.dumps({
        "scope": list(scope),
        "edge_port": EDGE_PORT,
        "api": ctx["api"],
        "design_id": design_id,
        "parent_run_id": run_id,
        "proposal_id": seed["proposal_id"],
        "landings": list(landings),
        "note": "票据 URL 只打印在栈日志（ONE-TIME SCRATCH 行）；凭据绝不写入本文件。",
    }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _log(f"汇总已落盘 → {OUT}")
    for path in landings:
        _log(f"UI 入口：{path}")
    # 让首轮票据先打完再返回，日志里一定能看到 ONE-TIME SCRATCH 行。
    time.sleep(2.0)
    return 0


if __name__ == "__main__":
    raise SystemExit("本模块只能由 serve_unified_isolated.py --driver 调用")
