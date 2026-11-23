/**
 * 失败现场 → RTL 的联动入口。
 *
 * 报告里没有"失败的源码行号"字段，所以这里**不生成行号**：
 *
 * * 阶段带测试侧失败窗口（``failure_context.json``）时，列出失败 cycle 采样到的
 *   公开信号名；点击后跳到 RTL 页按整词做文本匹配（与 ``?signal=`` 同一语义，
 *   不声称是失败位置）。
 * * 没有窗口时只提供"打开 RTL 编辑器"入口，并明确写出行号不可得。
 */
import { useEffect, useState } from "react";

import { artifactText, type ApiClient } from "../api/client";
import type { RTLBundle, SourceLocation, StageResult } from "../api/types";
import { errorMessage } from "../lib/errors";

/** 与 failure_window.py 的 SignalSample 同构：信号名是普通标识符。 */
const SIGNAL_RE = /^[A-Za-z][A-Za-z0-9_]{0,47}$/;

type WindowState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "empty" }
  | { phase: "failed"; message: string }
  | { phase: "ready"; signals: string[] };

/** 只取最后一个采样（失败 cycle）里的信号名；结构与上限不符时按"没有窗口"处理。 */
export function failureWindowSignals(text: string): string[] {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return [];
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return [];
  const samples = (parsed as { samples?: unknown }).samples;
  if (!Array.isArray(samples) || samples.length === 0 || samples.length > 64) {
    return [];
  }
  const last = samples[samples.length - 1] as { signals?: unknown } | null;
  const signals = last?.signals;
  if (typeof signals !== "object" || signals === null || Array.isArray(signals) || Object.keys(signals).length > 64) {
    return [];
  }
  return Object.keys(signals).filter((name) => SIGNAL_RE.test(name));
}

/** 隐藏窗口不读取；优先取实际失败的公开suite，而非聚合主suite的窗口。 */
export function publicFailureWindow(stage: StageResult) {
  if (stage.stage !== "visible" || !stage.simulation) return null;
  return [stage.simulation, ...(stage.simulation.additional_suites ?? [])].find((suite) =>
    suite.failures > 0 && suite.failure_window && !suite.failure_window.name.startsWith("private-mutation-"))?.failure_window ?? null;
}

export function boundSourceLocations(stage: StageResult, bundle?: RTLBundle | null): SourceLocation[] {
  if (stage.stage !== "lint" || !bundle?.digest || stage.bundle_digest !== bundle.digest) return [];
  return (stage.source_locations ?? []).filter((location) => {
    const file = bundle.files.find((item) => item.path === location.path);
    return location.schema_version === 1 && location.bundle_digest === bundle.digest
      && Number.isSafeInteger(location.line) && location.line > 0 && file !== undefined
      && location.artifact.name === file.artifact.name && location.artifact.run_id === file.artifact.run_id
      && location.artifact.version === file.artifact.version && location.artifact.checksum === file.artifact.checksum
      && stage.artifacts.some((ref) => ref.name === location.evidence.name && ref.run_id === location.evidence.run_id
        && ref.version === location.evidence.version && ref.checksum === location.evidence.checksum);
  });
}

export interface FailureFixLinksProps {
  client: ApiClient;
  runId: string;
  /** 失败阶段的最终尝试（与失败列表里展示的一致）。 */
  stage: StageResult;
  /** 报告里是否有 RTL Artifact；没有就没有可编辑的候选。 */
  hasRtl: boolean;
  onOpenRtl: () => void;
  onLocateSignal: (name: string) => void;
  bundle?: RTLBundle | null;
  onLocateSource?: (location: SourceLocation) => void;
}

export function FailureFixLinks({
  client,
  runId,
  stage,
  hasRtl,
  onOpenRtl,
  onLocateSignal,
  bundle,
  onLocateSource,
}: FailureFixLinksProps) {
  const locations = boundSourceLocations(stage, bundle);
  const windowRef = publicFailureWindow(stage);
  // ArtifactRef 没有 uri 字段；用 name@version 作为重新取数的键。
  const windowKey = windowRef === null ? null : `${windowRef.run_id}:${windowRef.name}@${windowRef.version}:${windowRef.checksum}`;
  const [state, setState] = useState<WindowState>({ phase: "idle" });

  useEffect(() => {
    if (windowRef === null) {
      setState({ phase: "idle" });
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setState({ phase: "loading" });
    client
      .fetchArtifact(runId, windowRef, controller.signal)
      .then(async (file) => {
        if (cancelled) {
          return;
        }
        const signals = failureWindowSignals(await artifactText(file, windowRef, 64 * 1024, !!bundle));
        if (!cancelled) setState(signals.length > 0 ? { phase: "ready", signals } : { phase: "empty" });
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setState({ phase: "failed", message: errorMessage(cause) });
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
    // windowRef 的对象身份随报告刷新变化；用 name@version 做键，避免无意义重取。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, runId, windowKey, bundle?.digest]);

  return (
    <div className="failure-fix">
      {locations.length > 0 && onLocateSource ? <div className="row">
        <span className="muted">Native tool diagnostic positions on this bundle, not simulation failure locations:</span>
        {locations.map((location, index) => <button type="button" className="link-button" key={index}
          onClick={() => onLocateSource(location)}>{location.tool} · {location.path}:{location.line}</button>)}
      </div> : <p className="muted">
        The report stores no source line for a failure, so there is no line to jump to. Open the
        RTL editor to locate the code, then fix it and re-run from the design entry.
      </p>}
      <div className="row">
        <button type="button" className="button" onClick={onOpenRtl} disabled={!hasRtl}>
          Open RTL editor
        </button>
        {hasRtl ? null : (
          <span className="muted">No RTL artifact is stored for this run.</span>
        )}
      </div>
      {windowRef === null ? null : state.phase === "loading" ? (
        <p className="muted">Loading failure window…</p>
      ) : state.phase === "failed" ? (
        <p className="inline-error">{state.message}</p>
      ) : state.phase === "empty" ? (
        <p className="muted">
          The recorded failure window has no usable signal names, so nothing can be located
          automatically.
        </p>
      ) : state.phase === "ready" ? (
        <div className="row">
          <span className="muted">
            Signals sampled at the failing cycle (text match in RTL, not a failure location):
          </span>
          {state.signals.map((name) => (
            <button
              key={name}
              type="button"
              className="link-button"
              onClick={() => onLocateSignal(name)}
            >
              {name}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
