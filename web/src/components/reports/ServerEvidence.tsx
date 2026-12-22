import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import type {
  FormalPayload, ReportArtifactSource, ReportDetail, ReportSubResource,
  ReportSubResourcePresence, SynthesisPayload, TestcasePayload, WaveformIndexPayload,
  WorkspaceClient,
} from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { CapabilityNotice } from "../CapabilityNotice";

/**
 * 服务端解析的报告证据。
 *
 * 与 `Manifest` 区块的区别是刻意的：这里一个字节都不下载，也不在浏览器里解析
 * results.xml / VCD，只呈现服务端从「已登记版本 + SHA-256 复验通过的产物」里
 * 算出来的结构化投影。两套口径并列显示、互不顶替（红线 1、9）。
 *
 * 可用性三态必须原样呈现：`NOT_PUBLISHED` 是「清单里没有」，`NOT_SUPPORTED` 是
 * 「有产物但服务端没有可复核的解析器」，两者都不得显示成 0 或空表。
 */
export interface ServerEvidenceProps {
  api: WorkspaceClient;
  id: string;
  /** null 表示让服务端按登记的权威 head 取，不猜版本。 */
  version: number | null;
  root: string;
}

/** 出处脚注：等宽、低调、集中展示 stage/name、文件名、字节数、checksum 与 fence。 */
function refs(source: readonly ReportArtifactSource[]) {
  return <ul className="rc-provenance">{source.map((ref) => <li key={`${ref.stage_id}:${ref.name}`}>
    <code>{ref.stage_id}/{ref.name}</code> · {ref.filename} · {ref.size_bytes} bytes · <code>{ref.checksum}</code>
    {" · attempt fence "}{ref.fence}
  </li>)}</ul>;
}

/** 可用性徽章：AVAILABLE / NOT_PUBLISHED / NOT_SUPPORTED 三态，颜色与语义一致。 */
function AvailabilityBadge({ value }: { value: string }) {
  const tone = value === "AVAILABLE" ? "is-available" : value === "NOT_SUPPORTED" ? "is-not_supported" : "is-not_published";
  return <span className={`rc-availability ${tone}`}>{value}</span>;
}

function Unavailable({ availability, reason }: { availability: string; reason: string | null }) {
  return <p role="status" className="muted">{availability === "NOT_SUPPORTED"
    ? `Not supported: ${reason ?? "The service gave no reason."}`
    : `Not published: ${reason ?? "The service gave no reason."}`}</p>;
}

/** 明细只在用户展开时请求：首屏不为一屏可用性表打出六次子资源读。 */
function LazySub<T>(props: {
  label: string;
  load: (signal: AbortSignal, stageId: string | null) => Promise<ReportSubResource<T> | null>;
  active: boolean;
  stageId: string | null;
  render: (payload: T) => ReactNode;
}) {
  const result = useAbortableLoad((signal) => props.active ? props.load(signal, props.stageId) : Promise.resolve(null),
    [props.active, props.stageId]);
  if (result.loading && props.active) return <p role="status">{`Loading ${props.label.toLowerCase()}…`}</p>;
  if (result.error) return <CapabilityNotice error={result.error} onRetry={result.refresh} capability={props.label} />;
  const view = result.data;
  if (!view) return null;
  if (view.availability !== "AVAILABLE") return <Unavailable availability={view.availability} reason={view.reason} />;
  if (!view.payload) return <p role="alert">The service reported this sub-resource as available but returned no payload.</p>;
  return <>{props.render(view.payload)}
    <button type="button" className="button small" onClick={result.refresh}>Re-read {props.label.toLowerCase()}</button></>;
}

function TestcaseEvidence({ payload }: { payload: TestcasePayload }) {
  const [page, setPage] = useState(0);
  const rows = payload.rows.slice(page * 50, page * 50 + 50);
  return <section className="rc-subresource-body" aria-label="Server-parsed testcases">
    <h4 style={{ margin: 0 }}>Testcases parsed by the service</h4>
    <p style={{ margin: 0 }}>{payload.counts.tests} tests · {payload.counts.failures} failures/errors · {payload.counts.skipped} skipped · expected {payload.expected_tests}</p>
    <p style={{ margin: 0 }}>Native verdict: <span className={`state-badge state-${payload.verdict.toLowerCase()}`}>{payload.verdict}</span></p>
    {payload.consistent
      ? <p className="muted" style={{ margin: 0 }}>The service re-derived these rows from the pinned results.xml and they match the manifest counts for this version.</p>
      : <p role="alert" style={{ margin: 0 }}>Row recount disagrees with the pinned manifest; no testcase conclusion is shown.</p>}
    <div className="table-scroll"><table className="data-table"><caption>Server-parsed testcase rows</caption>
      <thead><tr><th>Suite / Class</th><th>Testcase</th><th>Status</th><th>Time (s)</th><th>Message head</th></tr></thead>
      <tbody>{rows.map((row, index) => <tr key={`${page}:${index}`}>
        <td>{row.suite}<small>{row.classname}</small></td><td>{row.name}</td>
        <td><span className={`state-badge state-${row.status.toLowerCase()}`}>{row.status}</span></td>
        <td>{row.seconds ?? "Not published"}</td><td>{row.message_head || "None"}</td></tr>)}</tbody></table></div>
    <div className="rc-artifact-actions"><button type="button" className="button small" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>Previous rows</button>
      <button type="button" className="button small" disabled={(page + 1) * 50 >= payload.rows.length} onClick={() => setPage((value) => value + 1)}>Next rows</button></div>
    {refs([payload.source])}
  </section>;
}

function FormalEvidence({ payload }: { payload: FormalPayload }) {
  return <section className="rc-subresource-body" aria-label="Server-parsed formal evidence">
    <h4 style={{ margin: 0 }}>Formal (SymbiYosys) native status</h4>
    <p style={{ margin: 0 }}>Native status: {payload.native_status} · Verdict: {payload.verdict} · Mode: {payload.mode}</p>
    <p className="muted" style={{ margin: 0 }}>signoff: {String(payload.signoff)} · simulation PASS established: {String(payload.simulation_pass)}.
      {" "}A formal result does not replace a real simulation result.</p>
    <div className="table-scroll"><table className="data-table"><caption>Published formal metrics</caption><thead><tr><th>Metric</th><th>Value</th></tr></thead>
      <tbody>{Object.entries(payload.metrics).map(([key, value]) => <tr key={key}><td>{key}</td><td>{value}</td></tr>)}</tbody></table></div>
    {refs(payload.evidence)}
  </section>;
}

function SynthesisEvidence({ payload }: { payload: SynthesisPayload }) {
  const entries = Object.entries(payload.cell_types).sort((a, b) => b[1] - a[1]).slice(0, 40);
  return <section className="rc-subresource-body" aria-label="Server-parsed synthesis evidence">
    <h4 style={{ margin: 0 }}>Synthesis (Yosys) cell report</h4>
    <p style={{ margin: 0 }}>Cells: {payload.cells} · Top module: {payload.top_module ?? "Not pinned"} · Verdict: {payload.verdict}</p>
    <p className="muted" style={{ margin: 0 }}>signoff: {String(payload.signoff)} · simulation PASS established: {String(payload.simulation_pass)}.
      {" "}Area and timing are not derived from these counts.</p>
    <div className="table-scroll"><table className="data-table"><caption>Cell types (top 40)</caption><thead><tr><th>Cell type</th><th>Count</th></tr></thead>
      <tbody>{entries.map(([key, value]) => <tr key={key}><td>{key}</td><td>{value}</td></tr>)}</tbody></table></div>
    {refs(payload.evidence)}
  </section>;
}

/** 覆盖率与变异只回答「清单里有没有这类产物」，绝不给数字（红线 8、P8 未接）。 */
function ToolReportPresence({ api, id, version, kind, presence }: {
  api: WorkspaceClient; id: string; version: number | null; kind: "coverage" | "mutation"; presence: string;
}) {
  const [checked, setChecked] = useState<ReportSubResourcePresence | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function recheck() {
    setBusy(true); setError(null);
    try {
      const view = kind === "coverage" ? await api.reportCoverage(id, { version }) : await api.reportMutation(id, { version });
      setChecked(view);
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }
  return <div className="rc-attempt">
    <div className="rc-attempt-head"><strong>{kind === "coverage" ? "Coverage" : "Mutation"}{presence==="NOT_PUBLISHED" ? ": not published for this run." : ""}</strong>
      <AvailabilityBadge value={presence} /></div>
    <div className="rc-artifact-actions">
      <button type="button" className="button small" disabled={busy} onClick={() => void recheck()}>Ask the service for the {kind === "coverage" ? "coverage" : "mutation"} verdict</button>
    </div>
    {error ? <CapabilityNotice error={error} capability={`Report ${kind}`} /> : null}
    {checked ? <p role="status" className="muted" style={{ margin: 0 }}>{checked.availability === "AVAILABLE"
      ? "The service reports this evidence as available."
      : `${checked.availability}: ${checked.reason ?? "The service gave no reason."}`}</p> : null}
  </div>;
}

/**
 * 服务端波形索引 + 时间窗取样。
 *
 * 大 dump 不整体下载也能拿到信号表与窗口内的跳变点。返回的是窗口内的
 * **原始跳变点**，不是重采样波形；窗口外的值不推测，只在 `starts` 里
 * 标明来源是流内、页头还是未知。
 */
export function WaveformEvidence({ api, id, version, stageId, preferredPath }: {
  api: WorkspaceClient; id: string; version: number | null; stageId: string; preferredPath?: string;
}) {
  const [paths, setPaths] = useState<string[] | null>(null);
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const index = useAbortableLoad((signal) => api.reportWaveform(id, { version, stage_id: stageId }, signal), [api, id, version, stageId]);
  const view = index.data;
  const signals = view?.payload?.signals ?? [];
  const target = preferredPath && signals.filter(item => item.path === preferredPath).length === 1 ? preferredPath : null;
  const picked = paths ?? (preferredPath ? (target ? [target] : []) : signals.slice(0, 8).map((item) => item.path));
  async function sample(signal: AbortSignal, start: number, end: number) {
    return api.reportWaveformWindow(id, { version, stage_id: stageId, start_time: start, end_time: end, signals: picked }, signal);
  }
  const probe = useAbortableLoad<Awaited<ReturnType<typeof sample>> | null>(
    (signal) => range ? sample(signal, range.start, range.end) : Promise.resolve(null),
    [api, id, version, stageId, range?.start, range?.end, picked.join("\u0000")]);
  if (index.loading && !view) return <p role="status">Reading the server-side waveform index…</p>;
  if (index.error) return <CapabilityNotice error={index.error} onRetry={index.refresh} capability="Waveform index" />;
  if (!view) return null;
  if (view.availability !== "AVAILABLE" || !view.payload) {
    return <Unavailable availability={view.availability} reason={view.reason} />;
  }
  return <ServerWaveformTable index={view.payload} probe={probe} picked={picked} onPick={setPaths} preferredPath={preferredPath} target={target}
    onSample={(start, end) => setRange({ start, end })} />;
}

function ServerWaveformTable(props: {
  index: WaveformIndexPayload;
  probe: { data: Awaited<ReturnType<WorkspaceClient["reportWaveformWindow"]>> | null; error: unknown; loading: boolean; refresh: () => void };
  picked: string[];
  preferredPath?: string;
  target: string | null;
  onPick: (paths: string[]) => void;
  onSample: (start: number, end: number) => void;
}) {
  const [start, setStart] = useState(props.index.first_time === null ? "" : String(props.index.first_time));
  const [end, setEnd] = useState(props.index.last_time === null ? "" : String(props.index.last_time));
  const sampled = props.probe.data;
  return <section className="rc-subresource-body" aria-label="Server waveform index">
    <h4 style={{ margin: 0 }}>Waveform index from the service</h4>
    {props.preferredPath ? <p role="status">{props.target ? "Selected signal" : "Signal path is missing or ambiguous"} · <code>{props.preferredPath}</code></p> : null}
    <p style={{ margin: 0 }}>{props.index.signals.length} signals indexed
      {props.index.signals_truncated ? " · signal list truncated at the server cap" : ""}
      {" · "}{props.index.change_count} changes
      {" · span "}{props.index.first_time ?? "?"} → {props.index.last_time ?? "?"}
      {props.index.timescale ? ` · ${props.index.timescale}` : ""}</p>
    {props.index.never_changed.length ? <p className="muted" style={{ margin: 0 }}>{props.index.never_changed.length} signals never change in this dump.</p> : null}
    {props.index.change_count === 0 || props.index.first_time === null
      ? <p role="alert" style={{ margin: 0 }}>The indexed dump carries no time-ordered changes, so no window can be sampled.</p> : null}
    <div className="table-scroll"><table className="data-table"><caption>Indexed signals (paths, not identifiers)</caption>
      <thead><tr><th aria-label="Select signal" /><th>Path</th><th>Kind</th><th>Width</th><th>Initial</th><th>Changes</th></tr></thead>
      <tbody>{[...props.index.signals].sort((a, b) => Number(b.path === props.target) - Number(a.path === props.target)).map((item) => <tr key={`${item.path}:${item.symbol}`}>
        <td><input type="checkbox" aria-label={`Sample ${item.path}`} checked={props.picked.includes(item.path)}
          onChange={(event) => props.onPick(event.target.checked
            ? [...props.picked, item.path]
            : props.picked.filter((path) => path !== item.path))} /></td>
        <td><code>{item.path}</code><small>{item.name}{item.array_range ? ` ${item.array_range}` : ""}</small></td>
        <td>{item.kind}</td><td>{item.width ?? "-"}</td><td>{item.initial ?? "Not published"}</td><td>{item.changes}</td></tr>)}</tbody></table></div>
    <div className="rc-artifact-actions">
      <label className="muted" style={{ display: "grid", gap: 3, fontSize: 12 }}>Window start <input type="number" step="any" value={start} onChange={(event) => setStart(event.target.value)} /></label>
      <label className="muted" style={{ display: "grid", gap: 3, fontSize: 12 }}>Window end <input type="number" step="any" value={end} onChange={(event) => setEnd(event.target.value)} /></label>
      <button type="button" className="button small" disabled={!props.picked.length || !start || !end || Number(start) >= Number(end)}
        onClick={() => props.onSample(Number(start), Number(end))}>Sample {props.picked.length} selected signals</button>
    </div>
    <p className="muted" style={{ margin: 0 }}>The service returns the raw change points inside the window, not a resampled waveform.</p>
    {props.probe.loading ? <p role="status">Sampling the selected window…</p> : null}
    <CapabilityNotice error={props.probe.error} onRetry={props.probe.refresh} capability="Waveform window" />
    {sampled && sampled.availability !== "AVAILABLE"
      ? <Unavailable availability={sampled.availability} reason={sampled.reason} />
      : sampled?.payload ? <><p role="status" style={{ margin: 0 }}>{sampled.payload.points.length} of {sampled.payload.total_points} changes in
        [{sampled.payload.start_time}, {sampled.payload.end_time}){sampled.payload.truncated ? " · truncated by max_points" : ""}</p>
        <div className="table-scroll"><table className="data-table"><caption>Value at window start</caption>
          <thead><tr><th>Path</th><th>Value</th><th>Source</th><th>Last change before window</th></tr></thead>
          <tbody>{sampled.payload.starts.map((item) => <tr key={item.symbol}>
            <td><code>{item.symbol}</code></td><td>{item.value ?? "Unknown"}</td><td>{item.source}</td>
            <td>{item.last_time ?? "No change before the window"}</td></tr>)}</tbody></table></div>
        <div className="table-scroll"><table className="data-table"><caption>Change points in the window</caption>
          <thead><tr><th>Time</th><th>Symbol</th><th>Value</th><th>Radix</th></tr></thead>
          <tbody>{sampled.payload.points.map((item, order) => <tr key={`${item.time}:${item.symbol}:${order}`}>
            <td>{item.time}</td><td><code>{item.symbol}</code></td><td>{item.value}</td><td>{item.radix}</td></tr>)}</tbody></table></div>
        {refs([sampled.payload.source])}</> : null}
    {refs([props.index.source])}
  </section>;
}

/** 服务端子资源的固定 kind 与控制台措辞；不要在这里推断新 kind。 */
const SUBRESOURCE_LABELS: Record<string, string> = {
  testcases: "Testcases",
  formal: "Formal evidence",
  synthesis: "Synthesis evidence",
  coverage: "Coverage",
  mutation: "Mutation",
  waveform_index: "Waveform index",
};

export function ServerEvidence({ api, id, version, root }: ServerEvidenceProps) {
  const [stageId, setStageId] = useState<string | null>(null);
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const expand = (kind: string) => setOpened((value) => ({ ...value, [kind]: true }));
  const detail = useAbortableLoad((signal) => api.report(id, version, signal), [api, id, version]);
  // 只渲染形状完整的服务端投影：上游返错体时说不清而不是白屏，
  // 因为同一页面里还有下载字节复验的那套口径在正常工作。
  const shape = detail.data;
  const projection: ReportDetail | null = shape && shape.head && Array.isArray(shape.stages) && Array.isArray(shape.subresources) ? shape : null;
  const availability = new Map((projection?.subresources ?? []).map((item) => [item.kind, item]));
  const waveform = (projection?.stages ?? []).flatMap((stage) => stage.artifacts ?? []).find((ref) => ref.name === "waveform"
    || ref.filename.toLowerCase().endsWith(".vcd"));
  return <section className="rc-panel server-evidence" aria-labelledby="server-evidence-heading">
    <header className="rc-panel-head">
      <div><h2 id="server-evidence-heading">Server-parsed evidence</h2>
        <p className="rc-hint">Structured projection from registered, SHA-256-verified artifacts. No bytes are downloaded here.</p></div>
      {projection ? <span className={`state-badge state-${projection.head.current_state.toLowerCase()}`}>{projection.head.current_state}</span> : null}
    </header>
    <div className="rc-panel-body">
      <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability="Server report detail" />
      {detail.loading && !shape ? <p role="status">Reading the server-side report projection…</p> : null}
      {shape && !projection ? <p role="alert">The service returned a report projection this page cannot read.</p> : null}
      {projection ? <>
        <div className="rc-evidence-meta">
          <span className="badge badge-info">Manifest v{projection.head.version}</span>
          <span>{projection.head.size_bytes} bytes</span>
          <code>{projection.head.checksum}</code>
        </div>
        <p className="muted" style={{ margin: 0 }}>Published state at pinning: {projection.head.published_state}
          {projection.head.published_state !== projection.head.current_state ? ` · the run has since moved to ${projection.head.current_state}` : ""}.
          {" "}Neither state is a simulation verdict.</p>
        <dl className="rc-facts">
          <div className="rc-fact"><dt>Runtime</dt><dd>{projection.runtime_profile}@{projection.runtime_profile_version}</dd></div>
          <div className="rc-fact"><dt>Top module</dt><dd>{projection.top_module ?? "Not pinned"}</dd></div>
          <div className="rc-fact"><dt>Snapshot</dt><dd><code>{projection.snapshot_hash}</code></dd></div>
          <div className="rc-fact"><dt>Binding</dt><dd><code>{projection.binding_checksum}</code></dd></div>
        </dl>
        <div className="table-scroll"><table className="data-table"><caption>Sub-resource availability for this pinned manifest</caption>
          <thead><tr><th>Sub-resource</th><th>Availability</th><th>Reason / detail</th></tr></thead>
          <tbody>{projection.subresources.map((item) => <tr key={item.kind}>
            <td>{SUBRESOURCE_LABELS[item.kind] ?? item.kind}</td>
            <td><AvailabilityBadge value={item.availability} /></td>
            <td>{item.availability === "AVAILABLE"
              ? (item.kind === "waveform_index"
                ? <button type="button" className="button small" onClick={() => expand("waveform")}>Show waveform index on this page</button>
                : <button type="button" className="button small" onClick={() => expand(item.kind)}>Show on this page</button>)
              : (item.reason ?? "No reason published.")}</td></tr>)}</tbody></table></div>
        {projection.stages.length > 1 ? <label className="muted" style={{ display: "grid", gap: 4, fontSize: 12 }}>Stage for sub-resource reads
          <select value={stageId ?? ""} onChange={(event) => setStageId(event.target.value || null)}>
            <option value="">Service default (first matching stage)</option>
            {projection.stages.map((stage) => <option key={stage.stage_id} value={stage.stage_id}>{stage.stage_id}</option>)}
          </select></label> : null}
        <div className="rc-subresource">
          <details open={opened.testcases ?? false} onToggle={(event) => setOpened((value) => ({ ...value, testcases: event.currentTarget.open }))}>
            <summary>Testcase detail from the service</summary>
            <LazySub label="Testcases" active={opened.testcases ?? false} stageId={stageId}
              load={(signal, selected) => api.reportTestcases(id, { version, stage_id: selected }, signal)}
              render={(payload) => <TestcaseEvidence payload={payload} />} /></details>
          <details open={opened.formal ?? false} onToggle={(event) => setOpened((value) => ({ ...value, formal: event.currentTarget.open }))}>
            <summary>Formal detail from the service</summary>
            <LazySub label="Formal evidence" active={opened.formal ?? false} stageId={stageId}
              load={(signal, selected) => api.reportFormal(id, { version, stage_id: selected }, signal)}
              render={(payload) => <FormalEvidence payload={payload} />} /></details>
          <details open={opened.synthesis ?? false} onToggle={(event) => setOpened((value) => ({ ...value, synthesis: event.currentTarget.open }))}>
            <summary>Synthesis detail from the service</summary>
            <LazySub label="Synthesis evidence" active={opened.synthesis ?? false} stageId={stageId}
              load={(signal, selected) => api.reportSynthesis(id, { version, stage_id: selected }, signal)}
              render={(payload) => <SynthesisEvidence payload={payload} />} /></details>
          <ToolReportPresence api={api} id={id} version={version} kind="coverage"
            presence={availability.get("coverage")?.availability ?? "Not listed by the service"} />
          <ToolReportPresence api={api} id={id} version={version} kind="mutation"
            presence={availability.get("mutation")?.availability ?? "Not listed by the service"} />
          {waveform ? <p style={{ margin: 0 }}><Link to={`${root}/runs/${id}/waveforms/${encodeURIComponent(waveform.stage_id)}/${encodeURIComponent(waveform.name)}?manifest=${projection.head.version}&mode=index`}>
            Browse this waveform through the server index</Link>
            {" "}({waveform.size_bytes} bytes)</p> : <p className="muted" style={{ margin: 0 }}>No waveform is registered in this pinned manifest.</p>}
          {opened.waveform && waveform ? <WaveformEvidence api={api} id={id} version={version} stageId={waveform.stage_id} /> : null}
        </div>
      </> : null}
    </div>
  </section>;
}
