"""P6-e 驱动：真实受管 Run 造量（含补丁审批链）+ 回环一次性会话票据续签。

三步都在 ``serve_unified_isolated.py`` 已装配好的隔离栈进程内跑：

1. 复用 ``mr_browser_seed``：真实受管容器跑出 FAILED 父 Run（原生 results.xml 取证）
   与一个停在 PROPOSED 的补丁提案，留给浏览器点审批；
2. 继续走**完整补丁闭环**（真实受管父 Run → 登记提案 → 审批 → 派生子 Run → 真实受管
   子 Run），直到工作区里跨 Run 的两个读取面都超过前端单页上限 50：
   ``platform_unified_runs`` 的条数（All Runs 的游标翻页）与通知类事件条数
   （``NotificationFeed`` 的 Load older）。这样浏览器里出现的是真实截断，
   而不是只靠单元测试证明；
3. 用仓库既有回环夹具 ``add_scratch_session_bootstrap`` 给既有隐式主体
   ``user:local-admin`` 签一次性会话票据。夹具窗口只有 900 秒，所以后台线程按轮
   续签，避免浏览器走查中途失效。

红线：不伪造任何仿真结论；Run/事件条数只统计工具真实写入的行；审批与派生走生产
PatchService 路径；票据只走既有回环夹具，不给产品路由加后门，也不写任何凭据。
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

#: 前端 RunTable / NotificationFeed 的单页条数；超过它服务端才会发游标、页面才会出现 Load older。
PAGE_LIMIT = 50
#: 两个读取面都要越过单页边界，留一点余量。
TARGET_EVENTS = PAGE_LIMIT + 8
TARGET_RUNS = PAGE_LIMIT + 4
#: 每轮 = 两个真实受管容器执行（父 Run + 子 Run）；到顶就如实报告。
MAX_CYCLES = 30
#: 有金样修复锚点的缺陷样本（``EDITS`` 的键），保证派生子 Run 跑的是修复后的 RTL。
CYCLE_BUGS = ("bug_full_off_by_one.sv", "bug_write_when_full.sv", "bug_fwft_dout.sv",
              "bug_reset_keeps_dout.sv")
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "CANCELED", "TIMEOUT", "OOM", "INTERRUPTED"}
WAIT_S = 600.0
POLL_S = 2.0
OUT = ROOT / "scratch" / "p6e_seed.json"
#: 同源边缘端口（scripts/serve_web.py）；Cookie 只按 host 匹配，端口不影响下发。
EDGE_PORT = 8100
#: 票据续签：每轮 2 张、间隔小于夹具 900 秒窗口，最多续到浏览器走查结束。
TICKET_ROUNDS = 12
TICKET_EACH = 2
TICKET_INTERVAL_S = 540.0


def _log(message: str) -> None:
    print(f"[p6e] {message}", file=sys.stderr, flush=True)


def _feed_counts(db: Any, scope_key: str, kinds: tuple[str, ...]) -> dict[str, int]:
    """只读统计真实落库的通知类事件，按 kind 分组。"""
    placeholders = ", ".join(["%s"] * len(kinds))
    with db.connection() as conn:
        rows = db.fetch_all(
            conn,
            f"SELECT kind, COUNT(*) AS total FROM platform_run_events "
            f"WHERE scope_key = %s AND kind IN ({placeholders}) GROUP BY kind",
            (scope_key, *kinds),
        )
    return {str(row["kind"]): int(row["total"]) for row in rows}


def _run_count(db: Any, scope_key: str) -> int:
    """只读统计工作区里真实存在的 Run 行数（All Runs 的分母）。"""
    with db.connection() as conn:
        row = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS total FROM platform_unified_runs WHERE scope_key = %s",
            (scope_key,),
        )
    return 0 if row is None else int(row["total"])


def _wait_terminal(runs: Any, scope: Any, run_id: str) -> Any:
    deadline = time.monotonic() + WAIT_S
    run = runs.get(scope=scope, run_id=run_id)
    while time.monotonic() < deadline:
        run = runs.get(scope=scope, run_id=run_id)
        if run is not None and run.state.value in TERMINAL:
            return run
        time.sleep(POLL_S)
    return runs.get(scope=scope, run_id=run_id)


def _one_cycle(tpl: Any, tdm: Any, opened: Any, protected: Any, index: int,
              from_seed: Any) -> dict[str, Any]:
    """跑一轮完整闭环：真实父 Run → 提案 → 审批 → 派生子 Run → 真实子 Run。"""
    from tests.integration.test_debug_execution_mysql import EDITS, EXAMPLE

    bug = CYCLE_BUGS[index % len(CYCLE_BUGS)]
    buggy = (EXAMPLE / "bugs" / bug).read_text(encoding="utf-8")
    fixed = from_seed._apply_golden_fix(buggy, EDITS[bug])
    fx = tpl.Harness(opened, agent=tdm.POLICY, text=buggy, assets=protected)
    record: dict[str, Any] = {"cycle": index, "bug": bug}
    parent = _wait_terminal(fx.runs, fx.scope, fx.submit(f"p6e-feed-{index}-{bug}").run_id)
    record["parent_run_id"] = parent.run_id if parent else None
    record["parent_state"] = parent.state.value if parent is not None else "MISSING"
    if parent is None or parent.state.value != "FAILED":
        record["stage"] = "PARENT_NOT_FAILED"
        return record
    proposal, _created = fx.register(parent.run_id, proposed={"rtl/fifo.sv": fixed})
    record["proposal_id"] = proposal.proposal_id
    fx.approve(parent.run_id, proposal.proposal_id,
               expected_version=proposal.decision_version, comment="P6-e 实机验收")
    record["stage"] = "APPROVED"
    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    record["child_run_id"] = receipt.child_run_id
    child = _wait_terminal(fx.runs, fx.scope, receipt.child_run_id)
    record["child_state"] = child.state.value if child is not None else "MISSING"
    record["stage"] = "DONE"
    return record


def _keep_signing_tickets(app: Any, context: Any, api: str, landing: str,
                          stop: threading.Event) -> None:
    """按轮续签一次性票据（夹具窗口 900s），URL 只打日志、不落任何文件。

    隔离实例跑在 ``local_token`` 鉴权下，而该模式只接受 ``issuer == "local"`` 的会话
    （见 ``app/api/v3/deps.py``），所以这里的夹具会话必须用同一个 issuer，否则
    浏览器拿到 Cookie 也会被判为“不是本地开发者会话”。
    """
    from scratch.unified_h_browser import add_scratch_session_bootstrap

    for round_no in range(TICKET_ROUNDS):
        if stop.is_set():
            return
        add_scratch_session_bootstrap(app, context, api,
                                      tuple([("local-admin", landing)] * TICKET_EACH),
                                      issuer="local")
        _log(f"第 {round_no + 1} 轮票据已签发（每张仅能用一次，15 分钟内有效）")
        stop.wait(TICKET_INTERVAL_S)


def run(ctx: dict[str, Any]) -> int:
    import scratch.tools.mr_browser_seed as from_seed
    from app.api.v3.deps import CONTEXT_ATTR
    from app.events.store import NOTIFICATION_KINDS
    from app.persistence.space_store import SpaceAdminStore
    from scratch.tools.mr_browser_seed import run as seed_run

    db = ctx["database"]
    scope_tuple = tuple(ctx["scope"])
    worker_scope = SpaceAdminStore(db).resolve_workspace(*scope_tuple)
    kinds = tuple(sorted(NOTIFICATION_KINDS))

    # 沿用同一个 suffix 重启时，上一轮的 Run 与幂等键都还在库里：重跑种子会撞
    # 「Run 幂等键已用于其他运行请求」，数据已经够就不用再造。
    existing = _run_count(db, worker_scope.scope_key)
    if existing > PAGE_LIMIT:
        _log(f"复用已有造量：库里已有 {existing} 个 Run，跳过 mr_browser_seed")
    else:
        rc = seed_run(ctx)
        if rc != 0:
            _log(f"mr_browser_seed 退出码 {rc}，不再继续")
            return rc

    import tests.integration.test_debug_execution_mysql as tdm
    import tests.integration.test_patch_lineage_mysql as tpl
    from tests.support.unified_mysql import UnifiedMySQLFixture

    opened = UnifiedMySQLFixture(database=db, artifacts=ctx["artifacts"],
                                container_name=ctx.get("mysql_container", ""))
    protected = tdm.assets()

    events = _feed_counts(db, worker_scope.scope_key, kinds)
    runs = _run_count(db, worker_scope.scope_key)
    _log(f"种子后：Run = {runs}，通知事件 = {sum(events.values())}（{events}）")

    cycles: list[dict[str, Any]] = []
    for index in range(MAX_CYCLES):
        if runs > TARGET_RUNS and sum(events.values()) > TARGET_EVENTS:
            break
        try:
            record = _one_cycle(tpl, tdm, opened, protected, index, from_seed)
        except Exception as exc:  # noqa: BLE001 - 单轮失败要如实记录后继续，不能中断验收
            record = {"cycle": index, "stage": "ERROR", "error": f"{type(exc).__name__}: {exc}"}
        cycles.append(record)
        events = _feed_counts(db, worker_scope.scope_key, kinds)
        runs = _run_count(db, worker_scope.scope_key)
        _log(f"轮 {index} → {record.get('stage')} {record.get('error', '')}；"
             f"Run 累计 = {runs}，通知事件累计 = {sum(events.values())}")

    if runs <= PAGE_LIMIT:
        _log(f"Run 只有 {runs} 条（≤ 单页 {PAGE_LIMIT}），All Runs 不会出现 Load older")
    if sum(events.values()) <= PAGE_LIMIT:
        _log(f"通知事件只有 {sum(events.values())} 条（≤ 单页 {PAGE_LIMIT}），"
             f"通知流不会出现 Load older")

    app = ctx.get("app")
    if app is None:
        _log("ctx 未带 app 对象，无法挂一次性会话票据")
        return 1
    context = getattr(app.state, CONTEXT_ATTR)
    if context.database.settings.profile.value != "scratch":
        _log("不是 scratch 库，拒绝签发测试会话")
        return 1
    landing = (f"http://127.0.0.1:{EDGE_PORT}/workspaces/"
               f"{'/'.join(scope_tuple)}/runs")
    threading.Thread(target=_keep_signing_tickets, daemon=True,
                     args=(app, context, ctx["api"], landing, threading.Event())).start()

    prior_cycles: list[dict[str, Any]] = []
    if OUT.exists():
        try:
            prior_cycles = list(json.loads(OUT.read_text(encoding="utf-8")).get("cycles", []))
        except (OSError, ValueError):
            prior_cycles = []

    OUT.write_text(
        json.dumps({
            "scope": list(scope_tuple),
            "scope_key": worker_scope.scope_key,
            "workspace_runs": runs,
            "notification_events": sum(events.values()),
            "by_kind": events,
            "cycles": cycles or prior_cycles,
            "cycles_source": "本轮真实记录" if cycles else "沿用上一轮的真实记录（本轮未再造量）",
            "api": ctx["api"],
            "edge_port": EDGE_PORT,
            "landing": landing,
            "note": "票据 URL 只打印在栈日志；父 Run 与待审批提案见 scratch/mr_browser_seed.json",
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _log(f"汇总已落盘 → {OUT}")
    _log(f"UI 入口：{landing}")
    return 0


if __name__ == "__main__":
    raise SystemExit("本模块只能由 serve_unified_isolated.py --driver 调用")
