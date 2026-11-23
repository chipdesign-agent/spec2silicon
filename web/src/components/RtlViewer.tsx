/**
 * RTL 只读源码视图：Monaco 编辑（SystemVerilog 高亮）+ 行锚点（``?line=82``）
 * + 波形信号联动（``?signal=fifo.wr_en``）。
 *
 * 事实边界，写在这里也写进界面文案：
 *
 * * 行号只是文件行序。服务端没有提供失败位置字段，这里也不造一个。
 * * 信号 → 行是**纯文本匹配**：联动条上的 chip 只列声明候选行，编辑器里高亮的是
 *   该标识符的**全部出现处**（整词，跳过注释与字符串）。两者都不是 elaboration
 *   结果，也不代表连通性，更不是失败位置。
 * * Monaco 只在浏览器实例化；jsdom（``MODE === "test"``）与加载失败时都退回纯文本，
 *   两条路径的行号与高亮语义一致。
 */
import { lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { artifactText, type ApiClient } from "../api/client";
import type { ArtifactRef, RTLBundle } from "../api/types";
import { MAX_SOURCE_BYTES as BUNDLE_SOURCE_BYTES } from "../lib/options";
import { errorMessage } from "../lib/errors";
import { shortChecksum } from "../lib/format";
import {
  EMPTY_OCCURRENCE_SCAN,
  findSignalLines,
  findSignalOccurrences,
  signalLeaf,
  type SignalLineMatch,
  type SignalOccurrence,
  type SignalOccurrenceScan,
} from "../lib/signalLines";
import { MAX_SOURCE_BYTES, numberedLines, type SourceLine } from "../lib/sourceLines";

// Monaco 单独分包：只有真正进 RTL 页签、且运行在浏览器里才下载。
const CodeEditor = lazy(() => import("./CodeEditor"));

/** jsdom 没有布局与 ResizeObserver，Monaco 建实例必挂；测试固定走纯文本回退。 */
const CAN_RUN_MONACO = import.meta.env.MODE !== "test";

type ViewerState =
  | { phase: "loading" }
  | { phase: "ready"; lines: SourceLine[]; text: string; truncated: boolean }
  | { phase: "error"; message: string };

export interface RtlViewerProps {
  client: ApiClient;
  runId: string;
  artifact: ArtifactRef;
  bundle?: RTLBundle | null;
  requestedFile?: string | null;
  onSelectFile?: (path: string) => void;
  /** URL 里的原始行号；越界由组件夹紧，非法值已被上游解析成 null。 */
  requestedLine: number | null;
  onSelectLine: (line: number) => void;
  /** 当前联动的 VCD 信号名（完整层次名）；null/undefined 表示未联动。 */
  signal?: string | null;
  /** 该 run 有没有可展示的波形；没有就不提供"Show in waveform"。 */
  hasWaveform?: boolean;
  onClearSignal?: () => void;
  onShowWaveform?: (signal: string) => void;
}

function PlainSource({
  lines,
  activeLine,
  occurrences,
  onSelectLine,
}: {
  lines: SourceLine[];
  activeLine: number | null;
  occurrences: readonly SignalOccurrence[];
  onSelectLine: (line: number) => void;
}) {
  const byLine = useMemo(() => {
    const map = new Map<number, SignalOccurrence[]>();
    for (const hit of occurrences) {
      const list = map.get(hit.line);
      if (list) {
        list.push(hit);
      } else {
        map.set(hit.line, [hit]);
      }
    }
    return map;
  }, [occurrences]);

  return (
    <ol className="rtl-lines">
      {lines.map((line) => {
        const target = line.number === activeLine;
        const hits = byLine.get(line.number) ?? [];
        return (
          <li
            key={line.number}
            className={`rtl-line${hits.length > 0 ? " is-occurrence" : ""}${target ? " is-target" : ""}`}
            aria-current={target ? "true" : undefined}
          >
            <button
              type="button"
              className="rtl-lineno"
              onClick={() => onSelectLine(line.number)}
              title={`Link line ${line.number}`}
            >
              {line.number}
            </button>
            <code className="rtl-code">
              {hits.length > 0
                ? renderOccurrences(line.text, hits)
                : line.text === ""
                  ? " "
                  : line.text}
            </code>
          </li>
        );
      })}
    </ol>
  );
}

/** 把一行拆成“普通文本 + 命中片段”，供纯文本回退路径做逐处高亮。 */
function renderOccurrences(text: string, hits: readonly SignalOccurrence[]): ReactNode[] {
  const nodes: ReactNode[] = [];
  let cursor = 0;
  for (const hit of hits) {
    const start = hit.start - 1;
    const end = hit.end - 1;
    if (start < cursor || start >= text.length) {
      continue;
    }
    if (start > cursor) {
      nodes.push(text.slice(cursor, start));
    }
    nodes.push(
      <mark key={`${hit.line}:${hit.start}`} className="ident-hit">
        {text.slice(start, end)}
      </mark>,
    );
    cursor = end;
  }
  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }
  return nodes;
}

export function RtlViewer(props: RtlViewerProps) {
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const bundle = props.bundle;
  if (!bundle) return <SingleRtlViewer {...props} />;
  const path = props.requestedFile ?? selectedFile ?? bundle.entry_file;
  const selected = bundle.files.find((file) => file.path === path);
  return <div className="stack">
    <p className="muted">Complete bundle · top: {bundle.top} · entry: {bundle.entry_file} · parameters: {JSON.stringify(bundle.parameters)} · include: {bundle.include_dirs.join(", ")}. Files retain compilation order; rtl is only the entry compatibility reference.</p>
    <p className="muted mono">bundle {bundle.digest ?? "unknown"}</p>
    <div role="tablist" aria-label="RTL bundle files" className="row">
      {bundle.files.map((file, index) => <button key={file.path} type="button" role="tab" aria-selected={selected?.path === file.path}
        className="link-button" title={`${file.artifact.checksum} · v${file.artifact.version}`}
        onClick={() => { setSelectedFile(file.path); props.onSelectFile?.(file.path); }}>
        {index + 1}. {file.path} ({file.role}) · v{file.artifact.version}
      </button>)}
    </div>
    {selected ? <SingleRtlViewer key={`${selected.path}:${selected.artifact.checksum}`} {...props}
      artifact={selected.artifact} sourceLimit={BUNDLE_SOURCE_BYTES} logicalPath={selected.path} /> :
      <p className="inline-error">The selected path is not part of this bundle version. No other file or failure location is inferred.</p>}
  </div>;
}

function SingleRtlViewer({
  client,
  runId,
  artifact,
  requestedLine,
  onSelectLine,
  signal,
  hasWaveform = false,
  onClearSignal,
  onShowWaveform,
  sourceLimit = MAX_SOURCE_BYTES,
  logicalPath,
}: RtlViewerProps & { sourceLimit?: number; logicalPath?: string }) {
  const [state, setState] = useState<ViewerState>({ phase: "loading" });
  const [editorError, setEditorError] = useState<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setState({ phase: "loading" });
    setEditorError(null);

    client
      .fetchArtifact(runId, artifact, controller.signal)
      .then(async (file) => {
        if (cancelled) {
          return;
        }
        const truncated = logicalPath === undefined && file.blob.size > sourceLimit;
        const bounded = truncated ? { ...file, blob: file.blob.slice(0, sourceLimit) } : file;
        const text = await artifactText(bounded, artifact, sourceLimit, logicalPath !== undefined);
        if (!cancelled) {
          const lines = numberedLines(text);
          setState({
            phase: "ready",
            lines,
            text: lines.map((line) => line.text).join("\n"),
            truncated,
          });
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setState({ phase: "error", message: errorMessage(cause) });
        }
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [client, runId, artifact, sourceLimit, logicalPath]);

  const signalName = signal?.trim() ?? "";
  const matches = useMemo<SignalLineMatch[]>(() => {
    if (state.phase !== "ready" || signalName === "") {
      return [];
    }
    return findSignalLines(
      state.lines.map((line) => line.text),
      signalName,
    );
  }, [state, signalName]);

  const scan = useMemo<SignalOccurrenceScan>(() => {
    if (state.phase !== "ready" || signalName === "") {
      return EMPTY_OCCURRENCE_SCAN;
    }
    return findSignalOccurrences(
      state.lines.map((line) => line.text),
      signalName,
    );
  }, [state, signalName]);

  const markLines = scan.lines;
  const total = state.phase === "ready" ? state.lines.length : 0;

  // 行锚点优先；没有显式行号时落到第一条声明候选行，没有声明再用第一处出现。
  const activeLine: number | null =
    state.phase !== "ready" || total === 0
      ? null
      : requestedLine !== null
        ? Math.min(Math.max(1, requestedLine), total)
        : (matches[0]?.line ?? scan.lines[0] ?? null);

  // 出现处导航：只看出现行，不跨到声明以外的行。
  const previousLine =
    activeLine === null
      ? null
      : ([...scan.lines].reverse().find((line) => line < activeLine) ?? null);
  const nextLine =
    activeLine === null ? null : (scan.lines.find((line) => line > activeLine) ?? null);

  const useMonaco = CAN_RUN_MONACO && editorError === null;

  // 纯文本模式下把目标行滚到视口中间；jsdom 没有 scrollIntoView，必须判存在。
  useEffect(() => {
    if (useMonaco || activeLine === null) {
      return;
    }
    const node = bodyRef.current?.querySelector<HTMLElement>(".rtl-line.is-target");
    if (node && typeof node.scrollIntoView === "function") {
      node.scrollIntoView({ block: "center" });
    }
  }, [activeLine, state, useMonaco]);

  if (state.phase === "loading") {
    return <p className="muted">Loading RTL source…</p>;
  }
  if (state.phase === "error") {
    return <p className="inline-error">{state.message}</p>;
  }
  if (state.lines.length === 0) {
    return <p className="muted">The RTL artifact is empty.</p>;
  }

  return (
    <div className="rtl-viewer">
      <div className="row toolbar rtl-header">
        <strong className="mono">{logicalPath ?? artifact.filename}</strong>
        <span className="muted">
          {total} line{total === 1 ? "" : "s"} · v{artifact.version}
        </span>
        <span className="muted mono" title={artifact.checksum}>
          {shortChecksum(artifact.checksum)}
        </span>
        {activeLine === null ? (
          <span className="muted">
            No line linked. Append <code>?tab=rtl&amp;line=82</code> to the URL to jump.
          </span>
        ) : (
          <span className="badge badge-muted">
            Line {activeLine} of {total}
          </span>
        )}
      </div>

      {signalName === "" ? null : (
        <div className="rtl-link-strip">
          <span className="badge badge-info">
            Signal <span className="mono">{signalName}</span>
          </span>
          {scan.total === 0 ? (
            <span className="muted">
              No occurrence of <span className="mono">{signalLeaf(signalName)}</span> in the loaded
              source (comments and strings excluded).
            </span>
          ) : (
            <>
              <span className="muted">
                Text match, not elaboration: {scan.total} code occurrence
                {scan.total === 1 ? "" : "s"} on {scan.lines.length} line
                {scan.lines.length === 1 ? "" : "s"} ({scan.declarationLines.length} declaration
                line{scan.declarationLines.length === 1 ? "" : "s"}). Comments and strings are
                skipped; candidates only, never failure locations, and not a connectivity result.
              </span>
              {scan.truncated ? (
                <span className="badge badge-warn">
                  Highlighting the first {scan.lines.length} line
                  {scan.lines.length === 1 ? "" : "s"} only.
                </span>
              ) : null}
              {matches.map((match) => (
                <button
                  key={match.line}
                  type="button"
                  className={`match-chip${match.line === activeLine ? " is-active" : ""}`}
                  aria-pressed={match.line === activeLine}
                  title={match.text.trim()}
                  onClick={() => onSelectLine(match.line)}
                >
                  L{match.line} · {match.keyword}
                </button>
              ))}
              {scan.lines.length > 1 ? (
                <>
                  <button
                    type="button"
                    className="link-button"
                    disabled={previousLine === null}
                    onClick={() => {
                      if (previousLine !== null) {
                        onSelectLine(previousLine);
                      }
                    }}
                  >
                    Previous occurrence
                  </button>
                  <button
                    type="button"
                    className="link-button"
                    disabled={nextLine === null}
                    onClick={() => {
                      if (nextLine !== null) {
                        onSelectLine(nextLine);
                      }
                    }}
                  >
                    Next occurrence
                  </button>
                </>
              ) : null}
            </>
          )}
          <span className="grow" />
          {hasWaveform && onShowWaveform ? (
            <button
              type="button"
              className="link-button"
              onClick={() => onShowWaveform(signalName)}
            >
              Show in waveform
            </button>
          ) : null}
          {onClearSignal ? (
            <button type="button" className="link-button" onClick={onClearSignal}>
              Clear link
            </button>
          ) : null}
        </div>
      )}

      {state.truncated ? (
        <p className="badge badge-warn">
          Source truncated at {Math.round(sourceLimit / 1024)} KiB; download the artifact for
          the full file.
        </p>
      ) : null}

      {editorError !== null ? (
        <p className="badge badge-warn">
          Monaco failed to load ({editorError}); showing plain text. Line links still work.
        </p>
      ) : null}

      <div className="rtl-body" ref={bodyRef}>
        {useMonaco ? (
          <Suspense
            fallback={
              <PlainSource
                lines={state.lines}
                activeLine={activeLine}
                occurrences={scan.occurrences}
                onSelectLine={onSelectLine}
              />
            }
          >
            <CodeEditor
              text={state.text}
              targetLine={activeLine}
              markLines={markLines}
              occurrences={scan.occurrences}
              onSelectLine={onSelectLine}
              onError={setEditorError}
            />
          </Suspense>
        ) : (
          <PlainSource
            lines={state.lines}
            activeLine={activeLine}
            occurrences={scan.occurrences}
            onSelectLine={onSelectLine}
          />
        )}
      </div>
    </div>
  );
}
