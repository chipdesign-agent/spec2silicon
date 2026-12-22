"""P6-e 真实 HTTP 取证：在跑着的隔离实例上核对 P6-a/b/c 的读取面。

只读，不改任何状态。会话来自仓库既有回环夹具签发的一次性票据
（``scratch/unified_h_browser.add_scratch_session_bootstrap``，仅 127.0.0.1、仅
scratch 库、单次使用、900 秒窗口）；票据 URL 只存在于隔离栈日志里。

三条链路各自取证，互不顶替：
* All Runs：服务端 design 过滤 + 游标翻页（P6-b）；
* 持久通知：跨 Run 事件流翻页 / run_id / kinds 过滤 / 保留天数（P6-c）；
* 报告：列表分页 + 详情页子资源，缺失的工具产物必须如实报缺失（P6-a）。

红线：这里断言的全是服务端真实返回的计数与标记，不做任何补写或推断。
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "scratch" / "tools" / "p6e-stack.log"
#: 第一轮日志：一次性本地开发令牌只在首次启动时打印（24h 内不重印），换进程后仍靠它取证。
LOG_ROUND1 = ROOT / "scratch" / "tools" / "p6e-stack.round1.log"
OUT = ROOT / "scratch" / "p6e_api_proof.json"
API = "http://127.0.0.1:8101"
EDGE = "http://127.0.0.1:8100"
SCOPE = "local/default/dev"
WS = f"/api/v3/workspaces/{SCOPE}"
TICKET_RE = re.compile(r"^ONE-TIME SCRATCH local-admin: (\S+/_scratch_session/\S+)", re.M)
EXPECTED_TESTS = 7


def _check(results: list[dict[str, Any]], name: str, ok: bool, detail: object) -> None:
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:200]}")


def _session() -> httpx.Client:
    text = LOG.read_text(encoding="utf-8", errors="replace")
    tickets = TICKET_RE.findall(text)
    if not tickets:
        raise SystemExit("栈日志里没有一次性票据，驱动可能还没跑到签发票据那一步")
    for url in reversed(tickets):
        probe = httpx.Client(timeout=10.0)
        response = probe.get(url, follow_redirects=False)
        if response.status_code == 303 and "cda_session" in response.cookies:
            client = httpx.Client(base_url=EDGE, timeout=20.0,
                                 cookies=dict(probe.cookies), follow_redirects=False)
            print(f"票据兑现成功（第 {tickets.index(url) + 1}/{len(tickets)} 张）→ {EDGE}")
            return client
        probe.close()
    raise SystemExit("所有票据都已失效（单次使用 / 15 分钟窗口）")


def _scan(client: httpx.Client, path: str, params: dict[str, Any], key: str) -> tuple[list[dict], int, list[str]]:
    """按游标翻完整个流；返回 (全部行, 服务端 total, 页错误)。"""
    rows: list[dict] = []
    seen: set[str] = set()
    errors: list[str] = []
    total = -1
    query = dict(params)
    for _page in range(400):
        response = client.get(path, params=query)
        if response.status_code != 200:
            errors.append(f"HTTP {response.status_code}: {response.text[:120]}")
            break
        body = response.json()
        total = int(body["total"])
        page = [item for item in body["items"] if str(item.get(key)) not in seen]
        seen.update(str(item.get(key)) for item in body["items"])
        rows.extend(page)
        if not body.get("has_more"):
            break
        query = {**params, "cursor": body["next_cursor"]}
    return rows, total, errors


def _proof_runs(client: httpx.Client, out: list[dict[str, Any]]) -> None:
    path = f"{WS}/runs"
    rows, total, errors = _scan(client, path, {"limit": 2, "order": "newest"}, "run_id")
    _check(out, "runs.cursor_page_walk_disjoint", not errors and len(rows) == total and total > 50,
           {"pages_total": total, "rows_scanned": len(rows), "errors": errors})
    first = client.get(path, params={"limit": 2, "order": "newest"})
    body = first.json() if first.status_code == 200 else {}
    _check(out, "runs.first_page_truncated",
           first.status_code == 200 and len(body.get("items", [])) == 2 and body.get("has_more") is True
           and body.get("complete") is False,
           {"status": first.status_code, "items": len(body.get("items", [])),
            "has_more": body.get("has_more"), "complete": body.get("complete")})
    stamps = [str(item["created_at"]) for item in rows]
    _check(out, "runs.order_newest_descending", stamps == sorted(stamps, reverse=True),
           {"head": stamps[:2], "tail": stamps[-2:]})

    design = (rows[0].get("design_id") or "") if rows else ""
    filtered = client.get(path, params={"limit": 100, "design_id": design, "order": "newest"})
    fbody = filtered.json() if filtered.status_code == 200 else {}
    fitems = fbody.get("items", [])
    _check(out, "runs.server_side_design_filter",
           filtered.status_code == 200 and bool(fitems)
           and all(item.get("design_id") == design for item in fitems)
           and int(fbody.get("total", 0)) < total,
           {"design_id": design, "matched": fbody.get("total"), "workspace_total": total})

    states = client.get(path, params={"limit": 100, "states": "PASSED"})
    sbody = states.json() if states.status_code == 200 else {}
    sitems = sbody.get("items", [])
    _check(out, "runs.state_filter",
           states.status_code == 200 and all(item.get("state") == "PASSED" for item in sitems)
           and len(sitems) > 0,
           {"passed_on_page": len(sitems), "total": sbody.get("total")})

    cursor = body.get("next_cursor") or ""
    tampered = cursor[:-2] + ("ab" if not cursor.endswith("ab") else "cd")
    bad = client.get(path, params={"limit": 2, "order": "newest", "cursor": tampered})
    _check(out, "runs.tampered_cursor_rejected", bad.status_code >= 400,
           {"status": bad.status_code, "body": bad.text[:120]})
    reuse = client.get(path, params={"limit": 5, "order": "newest", "cursor": cursor})
    _check(out, "runs.cursor_reuse_under_other_filters_rejected", reuse.status_code >= 400,
           {"status": reuse.status_code, "body": reuse.text[:120]})


def _proof_feed(client: httpx.Client, out: list[dict[str, Any]]) -> None:
    path = f"{WS}/notifications"
    anonymous = httpx.get(f"{EDGE}{path}", params={"limit": 2}, timeout=10.0)
    _check(out, "feed.anonymous_denied", anonymous.status_code in (401, 403),
           {"status": anonymous.status_code})

    rows, total, errors = _scan(client, path, {"limit": 2}, "event_id")
    _check(out, "feed.cursor_page_walk_disjoint", not errors and len(rows) == total and total > 50,
           {"pages_total": total, "rows_scanned": len(rows), "errors": errors})

    first_response = client.get(path, params={"limit": 2})
    if first_response.status_code != 200:
        _check(out, "feed.first_page_truncated", False,
               {"status": first_response.status_code, "body": first_response.text[:160]})
        return
    first = first_response.json()
    _check(out, "feed.first_page_truncated",
           len(first["items"]) == 2 and first["has_more"] is True and first["complete"] is False
           and first["retention_days"] == 7,
           {"items": len(first["items"]), "has_more": first["has_more"],
            "complete": first["complete"], "retention_days": first["retention_days"]})
    kinds = sorted({str(row["kind"]) for row in rows})
    _check(out, "feed.kinds_present",
           {"patch_proposed", "patch_decided", "run_child_created",
            "run_manifest_published"}.issubset(set(kinds)),
           {"observed": kinds, "available": sorted(first["available_kinds"])})
    stamps = [(str(row["created_at"]), int(row["event_id"])) for row in rows]
    _check(out, "feed.order_desc_by_time_then_id",
           stamps == sorted(stamps, key=lambda pair: (pair[0], pair[1]), reverse=True),
           {"head": stamps[:2], "tail": stamps[-2:]})

    one_run = str(rows[0]["run_id"]) if rows else ""
    scoped = client.get(path, params={"limit": 100, "run_id": one_run}).json()
    _check(out, "feed.run_id_filter",
           all(str(item["run_id"]) == one_run for item in scoped["items"])
           and 0 < int(scoped["total"]) < total,
           {"run_id": one_run, "matched": scoped["total"], "workspace_total": total})

    picked = client.get(path, params={"limit": 100, "kinds": "patch_decided"}).json()
    _check(out, "feed.kinds_filter",
           all(str(item["kind"]) == "patch_decided" for item in picked["items"]) and picked["filters"]["kinds"]
           == ["patch_decided"],
           {"matched": picked["total"], "echoed_filters": picked.get("filters")})

    blob = json.dumps(rows, ensure_ascii=False)
    leaked = [needle for needle in ("/mnt/", "C:\\", "BEGIN PRIVATE KEY", "password") if needle in blob]
    _check(out, "feed.payload_redacted", not leaked, {"needles_found": leaked})


def _proof_reports(client: httpx.Client, out: list[dict[str, Any]]) -> None:
    path = f"{WS}/reports"
    listing = client.get(path, params={"limit": 2})
    body = listing.json() if listing.status_code == 200 else {}
    items = body.get("items", [])
    _check(out, "reports.list_page_truncated", listing.status_code == 200 and len(items) == 2
           and body.get("total", 0) > 50 and body.get("has_more") is True,
           {"status": listing.status_code, "items": len(items), "total": body.get("total"),
            "has_more": body.get("has_more")})
    rows, total, errors = _scan(client, path, {"limit": 2}, "run_id")
    _check(out, "reports.list_cursor_exhausts", not errors and len(rows) == total and total > 50,
           {"total": total, "scanned": len(rows), "errors": errors})

    design = str(rows[0].get("design_id", "")) if rows else ""
    scoped = client.get(path, params={"limit": 100, "design_id": design})
    sbody = scoped.json() if scoped.status_code == 200 else {}
    _check(out, "reports.server_side_design_filter",
           scoped.status_code == 200 and bool(sbody.get("items"))
           and all(str(item.get("design_id")) == design for item in sbody.get("items", []))
           and 0 < int(sbody.get("total", 0)) < total,
           {"design_id": design, "matched": sbody.get("total"), "workspace_total": total})

    passed = next((row for row in rows if str(row.get("state")) == "PASSED"), None)
    if passed is None:
        _check(out, "reports.passed_child_available", False, {"reason": "没有 PASSED 的 Run 可取证"})
        return
    run_id = str(passed["run_id"])
    detail = client.get(f"{path}/{run_id}")
    _check(out, "reports.detail_ok", detail.status_code == 200,
           {"run_id": run_id, "status": detail.status_code,
            "states": (detail.json().get("current_state") if detail.status_code == 200 else None)})

    tests = client.get(f"{path}/{run_id}/testcases")
    tbody = tests.json() if tests.status_code == 200 else {}
    payload = tbody.get("payload") or {}
    counts = payload.get("counts") or {}
    case_rows = payload.get("rows") or []
    _check(out, "reports.testcases_from_native_results_xml",
           tests.status_code == 200 and tbody.get("availability") == "AVAILABLE"
           and len(case_rows) == EXPECTED_TESTS
           and int(counts.get("tests", -1)) == EXPECTED_TESTS
           and int(counts.get("failures", -1)) == 0
           and payload.get("consistent") is True
           and all(str(row.get("status")) == "PASSED" for row in case_rows),
           {"status": tests.status_code, "availability": tbody.get("availability"),
            "rows": len(case_rows), "counts": counts, "verdict": payload.get("verdict"),
            "consistent": payload.get("consistent"), "source": payload.get("source")})

    absent: dict[str, Any] = {}
    for name in ("coverage", "mutation", "formal", "synthesis", "waveform"):
        response = client.get(f"{path}/{run_id}/{name}")
        absent[name] = (response.status_code
                        if response.status_code != 200 else response.json())
    stated = {name: (value.get("availability") if isinstance(value, dict) else f"HTTP {value}",
                     (value.get("reason") if isinstance(value, dict) else None))
              for name, value in absent.items()}
    honest = all(
        isinstance(value, dict) and value.get("availability")
        in {"AVAILABLE", "NOT_PUBLISHED", "NOT_SUPPORTED"}
        and (value.get("availability") == "AVAILABLE" or value.get("reason"))
        and (value.get("availability") == "AVAILABLE" or value.get("payload") is None)
        for value in absent.values()
    )
    _check(out, "reports.absence_stated_not_faked", honest, stated)


def _proof_product_token(out: list[dict[str, Any]]) -> None:
    """产品自带的本地令牌路径：不借助任何夹具，并且它是一次性的。

    注意：一次性本地开发令牌只在实例首次启动时签发（24h 内不重印），并且**用过就没了**：
    第一个跑取证时会拿到 200 + 二次使用 401；之后任何一轮只会拿到 401。为了不把
    “已消费”误记为“能力缺失”，这里拆成三条各自可核的断言，不放宽任何判定。
    """
    text = "\n".join(path.read_text(encoding="utf-8", errors="replace")
                     for path in (LOG, LOG_ROUND1) if path.exists())
    match = re.findall(r"(cda_lt_[A-Za-z0-9_-]+)", text)
    if not match:
        _check(out, "token.bootstrap_available", False, {"reason": "栈日志里没有一次性本地开发令牌"})
        return
    token = match[-1]
    headers = {"Authorization": f"Bearer {token}"}
    first = httpx.get(f"{API}{WS}/runs", params={"limit": 1}, headers=headers, timeout=15.0)
    second = httpx.get(f"{API}{WS}/runs", params={"limit": 1}, headers=headers, timeout=15.0)
    consumed = first.status_code == 401 and "已被使用" in first.text
    _check(out, "token.bootstrap_read_ok", first.status_code == 200,
           {"status": first.status_code, "total": (first.json().get("total")
                                                   if first.status_code == 200 else first.text[:120]),
            "note": "本轮之前已被一次取证消费（单次使用）" if consumed else ""})
    _check(out, "token.bootstrap_single_use", second.status_code in (401, 403),
           {"status": second.status_code, "body": second.text[:120]})
    _check(out, "token.bootstrap_refusal_is_use_once", consumed,
           {"status": first.status_code, "body": first.text[:120],
            "expectation": "401 + 本地令牌已被使用，而不是静默降级或回退成长期凭据"})


def main() -> int:
    client = _session()
    health = client.get(f"{WS}/overview", params={"limit": 1})
    print(f"会话自检 GET overview → {health.status_code}")
    if health.status_code != 200:
        raise SystemExit(f"会话不可用（{health.status_code}）：{health.text[:200]}")
    out: list[dict[str, Any]] = []
    _proof_product_token(out)
    _proof_runs(client, out)
    _proof_feed(client, out)
    _proof_reports(client, out)
    passed = sum(1 for item in out if item["ok"])
    summary = {
        "api": API, "edge": EDGE, "workspace": SCOPE,
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "checks": len(out), "passed": passed, "failed": len(out) - passed,
        "results": out,
    }
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"\n== {passed}/{len(out)} 通过；汇总 → {OUT} ==")
    client.close()
    return 0 if passed == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
