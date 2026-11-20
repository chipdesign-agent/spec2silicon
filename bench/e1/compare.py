"""E1 多模型对照表（Markdown）。

输入是 ``out/BENCH_<dataset>_<model>.json``（:mod:`bench.e1.runner` 的输出），
输出是一张可直接贴进汇报的 Markdown 表：总体 + 按设计/算子分层 + Wilson 区间。

这里只做"读结果、排版"，不重算任何结论；所有数字来自结果文件里的 summary。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

METRIC_COLUMNS = (
    ("fix_rate", "修复率"),
    ("pass_at_1", "pass@1"),
    ("pass_at_k", "pass@k"),
    ("threshold_rejected_rate", "阈值拒单率"),
    ("format_error_rate", "格式错误率"),
    ("locate_hit_rate", "定位命中率"),
    ("avg_rounds", "平均轮次"),
    ("avg_edit_ratio", "edit_ratio"),
    ("hidden_overfit_rate", "隐藏过拟合率"),
)


def load_result(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _fmt_interval(low: Any, high: Any) -> str:
    if low is None or high is None:
        return "-"
    return f"[{low:.3f}, {high:.3f}]"


def _pass_at_k(summary: dict[str, Any]) -> str:
    block = summary.get("pass_at_k") or {}
    parts = [f"{key}={_fmt(value)}" for key, value in block.items() if value is not None]
    return ", ".join(parts) if parts else "-"


def _label(result: dict[str, Any]) -> str:
    return f"{result.get('model') or '-'} / {result.get('dataset') or '-'}"


def overall_table(results: list[dict[str, Any]]) -> str:
    header = (
        "| 模型 | 数据集 | runs | 样本 | 修复率 | Wilson 95% | pass@1 | pass@k | "
        "阈值拒单率 | 格式错误率 | 定位命中率 | 平均轮次 | edit_ratio | tokens(in/out) | "
        "模型耗时(s) | 成本(USD) | 隐藏过拟合率 |"
    )
    divider = "|" + "---|" * 17
    rows = [header, divider]
    for result in results:
        summary = result.get("summary") or {}
        wilson = summary.get("fix_rate_wilson") or {}
        tokens = f"{_fmt(summary.get('tokens_in'))}/{_fmt(summary.get('tokens_out'))}"
        rows.append(
            "| "
            + " | ".join(
                [
                    _fmt(result.get("model")),
                    _fmt(result.get("dataset")),
                    _fmt(summary.get("runs")),
                    _fmt(summary.get("samples")),
                    _fmt(summary.get("fix_rate")),
                    _fmt_interval(wilson.get("low"), wilson.get("high")),
                    _fmt(summary.get("pass_at_1")),
                    _pass_at_k(summary),
                    _fmt(summary.get("threshold_rejected_rate")),
                    _fmt(summary.get("format_error_rate")),
                    _fmt(summary.get("locate_hit_rate")),
                    _fmt(summary.get("avg_rounds"), 2),
                    _fmt(summary.get("avg_edit_ratio")),
                    tokens,
                    _fmt(summary.get("llm_elapsed_seconds"), 1),
                    _fmt(summary.get("cost_usd"), 4),
                    _fmt(summary.get("hidden_overfit_rate")),
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def _layer_table(results: list[dict[str, Any]], key: str, title: str) -> str:
    rows = [
        f"| 模型 | 数据集 | {title} | runs | 修复率 | Wilson 95% |",
        "|---|---|---|---|---|---|",
    ]
    for result in results:
        block = (result.get("summary") or {}).get(key) or {}
        for name, item in block.items():
            rows.append(
                "| "
                + " | ".join(
                    [
                        _fmt(result.get("model")),
                        _fmt(result.get("dataset")),
                        str(name),
                        _fmt(item.get("runs")),
                        _fmt(item.get("fix_rate")),
                        _fmt_interval(item.get("wilson_low"), item.get("wilson_high")),
                    ]
                )
                + " |"
            )
    return "\n".join(rows)


def failure_table(results: list[dict[str, Any]]) -> str:
    rows = [
        "| 模型 | 数据集 | 能力失败数 | 能力失败率 | 阈值拒单数 | 格式错误数 | 可见过/隐藏挂 |",
        "|---|---|---|---|---|---|---|",
    ]
    for result in results:
        summary = result.get("summary") or {}
        rows.append(
            "| "
            + " | ".join(
                [
                    _fmt(result.get("model")),
                    _fmt(result.get("dataset")),
                    _fmt(summary.get("capability_failure_runs")),
                    _fmt(summary.get("capability_failure_rate")),
                    _fmt(summary.get("threshold_rejected_runs")),
                    _fmt(summary.get("format_error_runs")),
                    _fmt(summary.get("hidden_overfit_runs")),
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def parallel_table(results: list[dict[str, Any]]) -> str:
    """主口径与并列口径并排：主口径不改，并列口径把阈值拒单从分母剔除。"""
    rows = [
        "| 模型 | 数据集 | 主 fix_rate | 主 Wilson 95% | 主分母 | "
        "不计阈值 fix_rate | 并列 Wilson 95% | 并列分母 | 阈值拒单数 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for result in results:
        summary = result.get("summary") or {}
        wilson = summary.get("fix_rate_wilson") or {}
        alt = summary.get("fix_rate_excluding_threshold_wilson") or {}
        rows.append(
            "| "
            + " | ".join(
                [
                    _fmt(result.get("model")),
                    _fmt(result.get("dataset")),
                    _fmt(summary.get("fix_rate")),
                    _fmt_interval(wilson.get("low"), wilson.get("high")),
                    _fmt(summary.get("runs")),
                    _fmt(summary.get("fix_rate_excluding_threshold")),
                    _fmt_interval(alt.get("low"), alt.get("high")),
                    _fmt(summary.get("fix_rate_excluding_threshold_denominator")),
                    _fmt(summary.get("threshold_rejected_runs")),
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def compare(results: list[dict[str, Any]]) -> str:
    lines = [
        "# E1 多模型对照（自动生成）",
        "",
        "数据来源：各结果文件里的 `summary` 字段；判定只来自真实 `results.xml`。",
        "",
        "## 总体",
        "",
        overall_table(results),
        "",
        "## 主口径 vs 并列口径（不计阈值拒单）",
        "",
        "主口径 `fix_rate` 分母是全部已跑 run（30% 阈值仍是产品门禁）；并列口径把因 "
        "`EDIT_RATIO_EXCEEDED` 被拒的 run 移出分母，用于看“若闸门放宽能修多少”。"
        "两者差异的成因见 `docs/benchmark_e1.md` §8.6，不得把并列口径当成主指标。",
        "",
        parallel_table(results),
        "",
        "## 按设计分层",
        "",
        _layer_table(results, "by_design", "设计"),
        "",
        "## 按缺陷类别/算子分层",
        "",
        _layer_table(results, "by_operator", "算子"),
        "",
        "## 失败构成（能力失败 vs 阈值拒单 vs 格式错误）",
        "",
        failure_table(results),
        "",
    ]
    overfits: list[str] = []
    for result in results:
        summary = result.get("summary") or {}
        samples = summary.get("hidden_overfit_samples") or []
        if samples:
            overfits.append(
                f"* {_label(result)}：{', '.join(str(item) for item in samples)}"
            )
    lines.append("## 可见通过但隐藏失败")
    lines.append("")
    lines.extend(overfits or ["* 无"])
    lines.append("")
    return "\n".join(lines)


def discover(inputs: list[Path] | None, directory: Path) -> list[Path]:
    if inputs:
        return list(inputs)
    return sorted(directory.glob("BENCH_*.json"))
