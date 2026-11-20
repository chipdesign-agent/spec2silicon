"""E1 指标计算（纯函数，便于单测）。

口径（全部来自真实运行记录，缺数据写 ``None`` 而不是猜）：

* ``pass@1``      —— 每个样本 ``c_i / n_i`` 的均值（无偏估计，不是"取第一次"）；
* ``pass@k``      —— 每个样本 ``1 - C(n_i-c_i, k)/C(n_i, k)`` 的均值，k > n_i 时为 None；
* Wilson 95% 区间 —— 二项比例区间，小样本下比正态近似稳；
* 因 30% 阈值被拒   —— 补丁因 ``EDIT_RATIO_EXCEEDED`` 被拒的运行数 / 总运行数；
* 补丁格式错误     —— 补丁因 ``NO_PATCH`` / ``MALFORMED_PATCH`` 被拒的运行数 / 总运行数，
  与"模型看懂了但改不对"的能力失败分开统计；
* 定位命中率       —— 有 truth 行号的运行里，``locate_hit`` 为 True 的比例；
* 隐藏集过拟合     —— 可见通过且**确实叫过模型**（rounds>0 或 llm_calls>0）的运行里，
  隐藏测试失败的比例。``rounds=0 且 llm_calls=0`` 的运行（缺陷在可见集下不可观测、
  工作流压根没叫模型）从分子与分母同时剔除并单列（``visible_pass_without_llm_calls_*``），
  否则会把“测试集盲区”误计为“模型过拟合”；
* 未完成（UNKNOWN）  —— status 不在 PASSED/FAILED 的运行（录制缺失、端点不可用、
  请求超时）单列为 ``unknown_runs`` / ``unknown_samples``。它们按历史口径仍计入
  ``runs``（保持与旧结果可比），但必须能被单独看见，不得当成能力失败解读。
* 不计阈值拒单（并列）—— 与主口径并列的第二行数字：把因 ``EDIT_RATIO_EXCEEDED``
  被拒的运行从分母剔除后的修复率（``fix_rate_excluding_threshold``）。主口径
  ``fix_rate`` **不变**（30% 阈值仍是产品门禁），两者差异与解读见
  ``docs/benchmark_e1.md`` §8.6；分母可核对（``..._denominator``）。
* 修复机会（新增，只加不改）—— ``opportunity_rate`` 记录“拿到修复机会的样本/应修样本”：
  补丁必须通过闸门并被应用（``patches.accepted > 0``）才算拿到机会；``conditional_fix_rate``
  是“拿到机会的样本里真正修好的比例”，与 ``fix_rate`` 并列，不替换。阈值拒单的独立统计
  （``threshold_rejected_samples`` / ``threshold_patches_*``）与“数学上不可能”分类来自
  :mod:`bench.e1.threshold_audit` 的离线判读，不重放、不调模型。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Any

from bench.e1.threshold_audit import FLOOR_OK, IMPOSSIBLE, UNKNOWN

Z_95 = 1.959963984540054

FORMAT_ERROR_CODES = ("NO_PATCH", "MALFORMED_PATCH")
THRESHOLD_CODE = "EDIT_RATIO_EXCEEDED"
#: E1.7 soft 契约的尺寸闸门：整体重写疑似（占比/绝对行数任一触发）
REWRITE_CODE = "REWRITE_SUSPECTED"


def wilson_interval(successes: int, total: int, z: float = Z_95) -> tuple[float | None, float | None]:
    """Wilson score 95% 置信区间；``total == 0`` 返回 ``(None, None)``（不猜）。"""
    if total <= 0:
        return (None, None)
    if successes < 0 or successes > total:
        raise ValueError("successes 必须在 [0, total] 内")
    phat = successes / total
    denominator = 1 + z * z / total
    center = (phat + z * z / (2 * total)) / denominator
    margin = (
        z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total)) / denominator
    )
    low = 0.0 if successes == 0 else max(0.0, center - margin)
    high = 1.0 if successes == total else min(1.0, center + margin)
    return (round(low, 4), round(high, 4))


def pass_at_k(n: int, c: int, k: int) -> float | None:
    """无偏 pass@k 估计：``1 - C(n-c, k)/C(n, k)``。"""
    if n <= 0 or k <= 0 or c < 0 or c > n:
        return None
    if k > n:
        return None
    if n - c < k:
        return 1.0
    return round(1.0 - math.comb(n - c, k) / math.comb(n, k), 6)


def ratio(successes: int, total: int) -> float | None:
    return round(successes / total, 4) if total else None


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _fixed(entry: dict[str, Any]) -> bool:
    """修好 = 工作流 PASSED + 可见通过 + 隐藏未被判失败（与 Phase 5.5 同口径）。"""
    return bool(
        entry.get("status") == "PASSED"
        and entry.get("visible_pass")
        and entry.get("hidden_pass") is not False
    )


def _accepted_patches(entry: dict[str, Any]) -> int:
    patches = entry.get("patches")
    if not isinstance(patches, dict):
        return 0
    raw = patches.get("accepted")
    return int(raw) if isinstance(raw, int) else 0


def _codes(entry: dict[str, Any]) -> list[str]:
    codes = entry.get("rejection_codes") or []
    return [str(code) for code in codes if code]


def is_format_error(entry: dict[str, Any]) -> bool:
    return any(code in FORMAT_ERROR_CODES for code in _codes(entry))


def is_threshold_rejected(entry: dict[str, Any]) -> bool:
    return THRESHOLD_CODE in _codes(entry)


def is_rewrite_suspected(entry: dict[str, Any]) -> bool:
    """soft 契约下被 ``REWRITE_SUSPECTED`` 拒过的 run（与 30% 拒单分开统计）。"""
    return REWRITE_CODE in _codes(entry)


def opportunity_block(entries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """OpportunityRate / ConditionalFixRate（样本级，并列口径，不替换主口径）。

    口径定义：

    * 应修样本 —— 至少有一次真实跑完（PASSED/FAILED）的样本；全是 UNKNOWN 的
      样本是环境问题，不进分母（与 ``evaluated_runs`` 同口径）。
    * 拿到修复机会 —— 该样本至少有一次补丁被接受并应用（``patches.accepted > 0``）。
      阈值拒单意味着补丁从未落地，不算机会。
    * 单列：可见测试本来就绿（rounds=0、无补丁直接 PASSED）的样本虽算“修好”，
      但没经过补丁闸门，不计入机会，只有样本名进 ``opportunity_without_patch_fixed_samples``。
    """
    evaluated = [entry for entry in entries if not is_unknown(entry)]
    by_sample: dict[str, list[dict[str, Any]]] = {}
    for entry in evaluated:
        by_sample.setdefault(str(entry.get("sample_id")), []).append(entry)
    opportunity: list[str] = []
    without_patch: list[str] = []
    for sample_id, items in sorted(by_sample.items()):
        if any(_accepted_patches(item) > 0 for item in items):
            opportunity.append(sample_id)
        elif any(_fixed(item) for item in items):
            without_patch.append(sample_id)
    opportunity_fixed = [
        sample_id
        for sample_id in opportunity
        if any(_fixed(item) for item in by_sample[sample_id])
    ]
    return {
        "expected_samples": len(by_sample),
        "opportunity_samples": len(opportunity),
        "opportunity_rate": ratio(len(opportunity), len(by_sample)),
        "opportunity_fixed_samples": len(opportunity_fixed),
        "conditional_fix_rate": ratio(len(opportunity_fixed), len(opportunity)),
        "opportunity_denominator": len(by_sample),
        "opportunity_without_patch_fixed_samples": sorted(without_patch),
    }


def threshold_audit_block(entries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """因 ``EDIT_RATIO_EXCEEDED`` 被拒的独立统计：按样本 / 按补丁 / 数学分类。

    “按补丁”的数据来自 runner 写入的 ``threshold_patches``（每条含 changed/total/
    floor/ratio/floor_ratio/math）；旧结果没这个字段时补丁级计数为 0，但样本级仍可统计。
    数学分类只看下界（见 :mod:`bench.e1.threshold_audit`），``floor_ok`` 不代表
    “换个小补丁就能过”，只能说“下界仍可行”。
    """
    runs = [entry for entry in entries if is_threshold_rejected(entry)]
    samples = sorted({str(entry.get("sample_id")) for entry in runs})
    all_samples = {str(entry.get("sample_id")) for entry in entries}
    patches: list[dict[str, Any]] = []
    for entry in entries:
        for item in entry.get("threshold_patches") or []:
            if isinstance(item, dict):
                patches.append({**item, "sample_id": str(entry.get("sample_id"))})
    by_sample: dict[str, int] = {}
    for item in patches:
        by_sample[item["sample_id"]] = by_sample.get(item["sample_id"], 0) + 1
    math_counts = {
        IMPOSSIBLE: sum(1 for item in patches if item.get("math") == IMPOSSIBLE),
        FLOOR_OK: sum(1 for item in patches if item.get("math") == FLOOR_OK),
        UNKNOWN: sum(1 for item in patches if item.get("math") == UNKNOWN),
    }
    return {
        "threshold_rejected_samples": samples,
        "threshold_rejected_sample_rate": ratio(len(samples), len(all_samples)),
        "threshold_patches": len(patches),
        "threshold_patches_impossible": math_counts[IMPOSSIBLE],
        "threshold_patches_floor_ok": math_counts[FLOOR_OK],
        "threshold_patches_unknown": math_counts[UNKNOWN],
        "threshold_patches_by_sample": dict(sorted(by_sample.items())),
        "threshold_patch_details": patches,
    }


def made_no_model_call(entry: dict[str, Any]) -> bool:
    """模型一次都没被叫（rounds=0 且 llm_calls=0）。

    只认严格的 0：``rounds=-1`` 是“未知”（工作流没产出摘要），不能当作“没叫过”，
    否则环境故障会被当成“测试集盲区”而从过拟合分母里消失。
    """
    return entry.get("rounds") == 0 and entry.get("llm_calls") == 0


def is_unknown(entry: dict[str, Any]) -> bool:
    """未真实跑完（PASSED/FAILED 以外，如录制缺失、端点超时）。"""
    return str(entry.get("status")) not in ("PASSED", "FAILED")


def _group_rate(entries: Iterable[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        groups.setdefault(str(entry.get(key) or "-"), []).append(entry)
    result: dict[str, dict[str, Any]] = {}
    for name, items in sorted(groups.items()):
        fixed = sum(1 for item in items if _fixed(item))
        low, high = wilson_interval(fixed, len(items))
        samples = {str(item.get("sample_id")) for item in items}
        result[name] = {
            "runs": len(items),
            "samples": len(samples),
            "fixed_runs": fixed,
            "fix_rate": ratio(fixed, len(items)),
            "wilson_low": low,
            "wilson_high": high,
        }
    return result


def summarize(entries: Sequence[dict[str, Any]], *, price: dict[str, float] | None = None) -> dict[str, Any]:
    """把逐次运行记录汇总成指标块（不改变任何原始字段）。"""
    runs = len(entries)
    samples: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        samples.setdefault(str(entry.get("sample_id")), []).append(entry)

    per_sample: list[dict[str, Any]] = []
    for sample_id, items in sorted(samples.items()):
        fixed = sum(1 for item in items if _fixed(item))
        per_sample.append(
            {
                "sample_id": sample_id,
                "runs": len(items),
                "fixed_runs": fixed,
                "rate": ratio(fixed, len(items)),
                "any_fixed": fixed > 0,
                "all_fixed": fixed == len(items),
            }
        )

    pass_at_1 = _mean([item["rate"] for item in per_sample if item["rate"] is not None])
    min_runs = min((item["runs"] for item in per_sample), default=0)
    pass_at_k_block: dict[str, float | None] = {}
    for k in (1, 2, 3, 5):
        if min_runs >= k:
            values = [
                pass_at_k(item["runs"], item["fixed_runs"], k) for item in per_sample
            ]
            pass_at_k_block[f"pass@{k}"] = _mean([v for v in values if v is not None])
        else:
            pass_at_k_block[f"pass@{k}"] = None

    fixed_runs = sum(1 for entry in entries if _fixed(entry))
    sample_any = sum(1 for item in per_sample if item["any_fixed"])
    low, high = wilson_interval(fixed_runs, runs)
    sample_low, sample_high = wilson_interval(sample_any, len(per_sample))

    format_errors = sum(1 for entry in entries if is_format_error(entry))
    threshold = sum(1 for entry in entries if is_threshold_rejected(entry))
    # 并列口径：阈值拒单出分母。阈值是工程侧硬闸门（双向计费下小文件极易超限），
    # 不是模型能力；这一行让"若闸门放宽能修多少"可核对，但主口径数字不做任何改动。
    without_threshold = [entry for entry in entries if not is_threshold_rejected(entry)]
    alt_fixed = sum(1 for entry in without_threshold if _fixed(entry))
    alt_low, alt_high = wilson_interval(alt_fixed, len(without_threshold))
    capability = sum(
        1
        for entry in entries
        if not _fixed(entry) and not is_format_error(entry) and not is_threshold_rejected(entry)
    )

    locate_values = [
        bool(entry["locate_hit"]) for entry in entries if entry.get("locate_hit") is not None
    ]
    rounds = [int(entry["rounds"]) for entry in entries if int(entry.get("rounds", -1)) >= 0]
    ratios = [
        float(entry["patches"]["edit_ratio"])
        for entry in entries
        if isinstance(entry.get("patches"), dict) and entry["patches"].get("edit_ratio") is not None
    ]
    tokens_in = sum(int(entry.get("tokens_in") or 0) for entry in entries)
    tokens_out = sum(int(entry.get("tokens_out") or 0) for entry in entries)
    reasoning = sum(int(entry.get("reasoning_tokens") or 0) for entry in entries)
    # 模型调用耗时来自工作流摘要（录制里逐调用 elapsed_s 之和）；旧录制缺字段→None
    elapsed_values = [
        float(entry["llm_elapsed_s"])
        for entry in entries
        if isinstance(entry.get("llm_elapsed_s"), (int, float))
    ]

    visible_pass = [entry for entry in entries if entry.get("visible_pass")]
    # 过拟合要求“模型真的参与了修复”：可见测试本来就全绿、工作流没叫模型的运行，
    # 隐藏测试失败说明缺陷在可见集下不可观测（测试集盲区），不是模型把可见测试背下来了。
    no_model_call = [entry for entry in visible_pass if made_no_model_call(entry)]
    visible_pass_measured = [
        entry for entry in visible_pass if not made_no_model_call(entry)
    ]
    overfit = [entry for entry in visible_pass_measured if entry.get("hidden_pass") is False]
    overfit_samples = sorted({str(entry.get("sample_id")) for entry in overfit})
    unknown = [entry for entry in entries if is_unknown(entry)]
    # --- E1.7 契约口径与软指标（只加不改）-------------------------------------
    rewrite = [entry for entry in entries if is_rewrite_suspected(entry)]
    patch_dicts = [
        entry["patches"] for entry in entries if isinstance(entry.get("patches"), dict)
    ]
    contract_modes = sorted(
        {str(entry["contract_mode"]) for entry in entries if entry.get("contract_mode")}
    )
    soft_over_30pct = [item for item in patch_dicts if item.get("soft_over_30pct") is True]
    hunks_values = [
        int(item["hunks"]) for item in patch_dicts if isinstance(item.get("hunks"), int)
    ]

    cost = None
    if price is not None:
        cost = round(
            tokens_in / 1_000_000 * float(price.get("input_per_mtok", 0.0))
            + tokens_out / 1_000_000 * float(price.get("output_per_mtok", 0.0)),
            6,
        )

    return {
        "runs": runs,
        "samples": len(per_sample),
        "fixed_runs": fixed_runs,
        "fix_rate": ratio(fixed_runs, runs),
        "fix_rate_wilson": {"low": low, "high": high},
        "pass_at_1": pass_at_1,
        "pass_at_k": pass_at_k_block,
        "sample_any_fixed": sample_any,
        "sample_any_fixed_rate": ratio(sample_any, len(per_sample)),
        "sample_any_fixed_wilson": {
            "low": sample_low,
            "high": sample_high,
        },
        "threshold_rejected_runs": threshold,
        "threshold_rejected_rate": ratio(threshold, runs),
        # 并列口径（只加不改）：修复机会率 / 有条件修复率 + 阈值拒单的按样本与按补丁统计
        **opportunity_block(entries),
        **threshold_audit_block(entries),
        # 并列口径（不改主口径）：被 30% 阈值拒过的 run 出分母后的修复率
        "fix_rate_excluding_threshold": ratio(alt_fixed, len(without_threshold)),
        "fix_rate_excluding_threshold_wilson": {"low": alt_low, "high": alt_high},
        "fix_rate_excluding_threshold_denominator": len(without_threshold),
        "fix_rate_excluding_threshold_fixed_runs": alt_fixed,
        "format_error_runs": format_errors,
        "format_error_rate": ratio(format_errors, runs),
        "capability_failure_runs": capability,
        "capability_failure_rate": ratio(capability, runs),
        "locate_hit_rate": ratio(sum(1 for value in locate_values if value), len(locate_values)),
        "locate_known_runs": len(locate_values),
        "avg_rounds": _mean([float(value) for value in rounds]),
        "avg_edit_ratio": _mean(ratios),
        # 软指标（E1.7）：口径、整体重写拒单、30% 记录位、块数分布
        "contract_modes": contract_modes,
        "rewrite_suspected_runs": len(rewrite),
        "rewrite_suspected_rate": ratio(len(rewrite), runs),
        "rewrite_suspected_samples": sorted({str(entry.get("sample_id")) for entry in rewrite}),
        "patch_measurements": len(patch_dicts),
        "soft_over_30pct_patches": len(soft_over_30pct),
        "soft_over_30pct_patch_rate": ratio(len(soft_over_30pct), len(patch_dicts)),
        "avg_hunks": _mean([float(value) for value in hunks_values]),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "reasoning_tokens": reasoning,
        "llm_elapsed_seconds": round(sum(elapsed_values), 3) if elapsed_values else None,
        "llm_elapsed_known_runs": len(elapsed_values),
        "cost_usd": cost,
        "runtime_cost_usd": cost,
        "hidden_overfit_runs": len(overfit),
        "hidden_overfit_rate": ratio(len(overfit), len(visible_pass_measured)),
        "hidden_overfit_samples": overfit_samples,
        # 分母可核对：可见通过且确实叫过模型的运行数
        "hidden_overfit_denominator": len(visible_pass_measured),
        "visible_pass_runs": len(visible_pass),
        # 可见通过但一次模型都没叫：不计入过拟合分子/分母，单列（测试集盲区）
        "visible_pass_without_llm_calls_runs": len(no_model_call),
        "visible_pass_without_llm_calls_samples": sorted(
            {str(entry.get("sample_id")) for entry in no_model_call}
        ),
        # 未完成（环境/服务故障）单列：按历史口径仍计入 runs，但不得当能力失败
        "unknown_runs": len(unknown),
        "unknown_rate": ratio(len(unknown), runs),
        "unknown_samples": sorted({str(entry.get("sample_id")) for entry in unknown}),
        "evaluated_runs": runs - len(unknown),
        "by_stratum": _group_rate(entries, "stratum"),
        "by_operator": _group_rate(entries, "operator"),
        "by_design": _group_rate(entries, "design"),
        "per_sample": per_sample,
    }


def is_fixed(entry: dict[str, Any]) -> bool:
    """公开口径：修好 = PASSED + 可见通过 + 隐藏未判失败。

    与 :func:`_fixed` 同一实现；给 runner 算"含/不含 gate_blocked 样本"两个
    修复率时复用，避免两处判断漂移。
    """
    return _fixed(entry)


def summarize_with_gate_blocked(
    entries: Sequence[dict[str, Any]], *, price: dict[str, float] | None = None
) -> dict[str, Any]:
    """非 gate_blocked 样本的完整指标 + 一份"把 gate_blocked 算进去"的修复率。

    ``gate_blocked`` 指缺陷类别与接口闸门结构性冲突、任何模型都不可能修好的样本
    （例：CirFix mux 的 port_width）。它们不进 ``fix_rate`` 分母（否则会把闸门的
    限制记成模型能力不足），但也不得隐去：``gate_blocked`` 块单列样本与原因，
    并同时给出 ``fix_rate_including_gate_blocked``，让两个口径都能被核对。

    只有真的跑完（``status`` ∈ PASSED/FAILED）的 blocked 样本才进"含"口径的分母：
    ``UNKNOWN``（录制缺失、工具不可用）是环境问题，记进 ``unknown_runs`` 单列，
    不能当成"模型没修好"去压低修复率。
    """
    blocked = [entry for entry in entries if entry.get("gate_blocked")]
    measured = [entry for entry in entries if not entry.get("gate_blocked")]
    summary = summarize(measured, price=price)
    summary["gate_blocked_runs"] = len(blocked)
    if blocked:
        usable = [entry for entry in blocked if str(entry.get("status")) in ("PASSED", "FAILED")]
        unknown = [entry for entry in blocked if str(entry.get("status")) not in ("PASSED", "FAILED")]
        blocked_fixed = sum(1 for entry in usable if _fixed(entry))
        measured_fixed = sum(1 for entry in measured if _fixed(entry))
        summary["fix_rate_including_gate_blocked"] = ratio(
            measured_fixed + blocked_fixed, len(measured) + len(usable)
        )
        summary["gate_blocked"] = {
            "runs": len(blocked),
            "samples": sorted({str(entry.get("sample_id")) for entry in blocked}),
            "evaluated_runs": len(usable),
            "fixed_runs": blocked_fixed,
            "unknown_runs": len(unknown),
            "unknown_samples": sorted({str(entry.get("sample_id")) for entry in unknown}),
            "reasons": sorted({str(entry.get("gate_blocked")) for entry in blocked}),
            "excluded_from_fix_rate": True,
            "gate_blocked_fixed_runs": blocked_fixed,
        }
    return summary
