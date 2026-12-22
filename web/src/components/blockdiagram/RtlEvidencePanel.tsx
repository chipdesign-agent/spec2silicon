import { useState } from "react";
import { Link } from "react-router-dom";

import type { SpaceRefV3 } from "../../api/enterprise";
import type { GateNetlistSlice, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useI18n } from "../../i18n/I18nContext";
import { loadManifest } from "../../lib/reportEvidence";
import { matchingWaveforms, requireRevisionEvidence, type RtlEvidenceSignal } from "../../lib/rtlEvidence";
import type { RtlIndex } from "../../lib/rtlIndex";
import { CapabilityNotice } from "../CapabilityNotice";

export interface RtlEvidenceAccess { api: WorkspaceClient; scope: SpaceRefV3; root: string }

export function RtlEvidencePanel({ access, index, mode, path, instance, net, target }: {
  access: RtlEvidenceAccess; index: RtlIndex; mode: "netlist" | "waveform"; path: string[];
  instance?: string; net?: string; target?: RtlEvidenceSignal;
}) {
  const zh = useI18n().lang === "zh";
  const { api, scope, root } = access;
  const [runId, setRunId] = useState("");
  const [cursor, setCursor] = useState<string>();
  const [cursorHistory, setCursorHistory] = useState<(string | undefined)[]>([]);
  const reports = useAbortableLoad(async signal => {
    const page = await api.reports({ design_id: index.design_id, q: index.revision_id, limit: 30, cursor }, signal);
    return { items: page.items.filter(row => row.design_id === index.design_id && row.design_revision_id === index.revision_id),
      next: page.next_cursor };
  }, [api, index, cursor]);
  const physical = useAbortableLoad(async signal => mode === "netlist"
    ? (await api.orfsRuns(30, signal, index.design_id)).filter(row => row.revisionId === index.revision_id && row.status === "succeeded")
    : [], [api, index, mode]);
  const run = reports.loading || reports.error ? undefined : reports.data?.items.find(row => row.run_id === runId);
  const evidence = useAbortableLoad(async signal => run
    ? loadManifest(api, scope, run.run_id, run.manifest_version, signal, run.manifest_checksum).then(result => {
      requireRevisionEvidence(result.value, index);
      return result.value;
    }) : null, [api, scope.tenant, scope.project, scope.workspace, run, index]);
  const manifest = evidence.loading || evidence.error || evidence.data?.run.run_id !== run?.run_id
    || evidence.data?.generation !== run?.manifest_version ? null : evidence.data;
  const stages = manifest?.stages ?? [];
  const syntheses = stages.flatMap(stage => stage.publication?.advanced?.kind === "synthesis"
    ? stage.publication.outputs.filter(({ ref }) => ref.filename === "netlist.json").map(({ ref }) => ({ stage, ref })) : []);
  const dumps = stages.flatMap(stage => {
    const ref = stage.publication?.simulation?.waveform;
    return ref?.filename.toLowerCase().endsWith(".vcd") ? [{ stage, ref }] : [];
  });
  const [artifactKey, setArtifactKey] = useState("");
  const candidates = mode === "netlist" ? syntheses : dumps;
  const optionKey = (candidate: (typeof candidates)[number]) => `${candidate.stage.stage_id}/${candidate.ref.name}`;
  const chosen = candidates.find(candidate => optionKey(candidate) === artifactKey) ?? candidates[0];
  const stage = chosen?.stage.stage_id;
  const ref = chosen?.ref;
  const artifactIdentity = JSON.stringify([run?.run_id, run?.manifest_version, stage, ref?.checksum, mode, path, instance, net]);
  const data = useAbortableLoad(async signal => {
    if (!run || !stage || !ref) return null;
    if (mode === "netlist") {
      const result = await api.reportNetlistSlice(run.run_id, { version: run.manifest_version, stage_id: stage, path, instance, net }, signal);
      if (!result.payload) throw new Error(result.reason ?? result.availability);
      const { source, slice } = result.payload;
      if (source.stage_id !== stage || source.name !== ref.name || source.filename !== ref.filename
        || source.checksum !== ref.checksum || source.attempt_id !== ref.attempt.attempt_id
        || source.fence !== ref.attempt.fence || source.size_bytes !== ref.size_bytes) {
        throw new Error(zh ? "局部网表与所选清单的综合产物不一致。" : "The netlist slice does not match the pinned synthesis artifact.");
      }
      return { artifactIdentity, kind: "netlist", value: slice } as const;
    }
    const wave = await api.reportWaveform(run.run_id, { version: run.manifest_version, stage_id: stage }, signal);
    const source = wave.payload?.source;
    if (source && (source.stage_id !== stage || source.name !== ref.name || source.checksum !== ref.checksum
      || source.attempt_id !== ref.attempt.attempt_id || source.fence !== ref.attempt.fence || source.size_bytes !== ref.size_bytes)) {
      throw new Error("Waveform index source does not match the pinned VCD.");
    }
    return { artifactIdentity, kind: "waveform", value: wave } as const;
  }, [api, run, stage, ref, mode, index.top, path, instance, net, zh]);
  const view = data.loading || data.error || data.data?.artifactIdentity !== artifactIdentity ? null : data.data;
  const waveform = view?.kind === "waveform" ? view.value : null;
  const matches = target && waveform?.payload ? matchingWaveforms(waveform.payload.signals, index.top, target) : [];

  return <section className="revision-evidence" aria-label={mode === "netlist" ? (zh ? "局部门级网表" : "Local gate netlist") : (zh ? "波形信号" : "Waveform signal")}>
    <label>{zh ? "选择本版本的运行" : "Run from this revision"}
      <select value={runId} disabled={reports.loading} onChange={event => { setRunId(event.target.value); setArtifactKey(""); }}>
        <option value="">{zh ? "选择 Run" : "Choose run"}</option>
        {reports.data?.items.map(row => <option key={row.run_id} value={row.run_id}>
          {row.run_id.slice(0, 10)} · {row.state} · v{row.manifest_version}
        </option>)}
      </select>
    </label>
    {cursorHistory.length ? <button type="button" className="button small" disabled={reports.loading} onClick={() => {
      setRunId(""); setCursor(cursorHistory.at(-1)); setCursorHistory(cursorHistory.slice(0, -1));
    }}>{zh ? "上一页" : "Previous runs"}</button> : null}
    {reports.data?.next ? <button type="button" className="button small" disabled={reports.loading} onClick={() => {
      setRunId(""); setCursorHistory([...cursorHistory, cursor]); setCursor(reports.data?.next ?? undefined);
    }}>{zh ? "更多运行" : "More runs"}</button> : null}
    {reports.loading || evidence.loading || data.loading ? <p role="status">{zh ? "正在读取运行产物…" : "Loading run evidence…"}</p> : null}
    <CapabilityNotice error={reports.error ?? evidence.error ?? data.error} capability="RTL run evidence" />
    {!reports.loading && !reports.error && reports.data?.items.length === 0 ? <p>{zh ? "此版本没有已发布的运行报告。" : "No published reports for this revision."}</p> : null}
    {manifest && !candidates.length ? <p>{mode === "netlist"
      ? (zh ? "该运行没有发布 Yosys 门级网表。" : "This run did not publish a Yosys gate netlist.")
      : (zh ? "该运行没有发布 VCD 波形。" : "This run did not publish a VCD waveform.")}</p> : null}
    {candidates.length > 1 ? <label>{zh ? "阶段" : "Stage"}<select value={chosen ? optionKey(chosen) : ""}
      onChange={event => setArtifactKey(event.target.value)}>
      {candidates.map(candidate => <option key={optionKey(candidate)} value={optionKey(candidate)}>{candidate.stage.stage_id}</option>)}
    </select></label> : null}
    {run ? <Link to={`${root}/reports/${run.run_id}?${new URLSearchParams({ manifest: String(run.manifest_version), design: index.design_id })}`}>
      {zh ? "打开固定版本报告" : "Open pinned report"}</Link> : null}
    {mode === "netlist" && physical.data?.length ? <details>
      <summary>{zh ? "同版本 ORFS 归档" : "ORFS archives for this revision"}</summary>
      <ul className="revision-contract-list">
        {physical.data.map(row => <li key={row.runId}>
          <Link to={`${root}/designs/${index.design_id}/implementation?${new URLSearchParams({ run: row.runId })}`}>
            {row.platform} · {row.runId.slice(0, 10)}</Link>
        </li>)}
      </ul>
    </details> : null}
    {view?.kind === "netlist" ? <NetlistCells value={view.value} /> : null}
    {run && stage && ref && waveform ? <>
      {target ? <p><code>{[index.top, ...target.scope, target.name].join(".")}</code> · {target.width} bit</p> : null}
      {matches.length ? <ul className="revision-contract-list">
        {matches.map(match => <li key={`${match.path}:${match.symbol}`}>
          {waveform.payload?.signals.filter(signal => signal.path === match.path).length === 1
            ? <Link to={waveformHref(root, run.run_id, run.manifest_version, stage, ref.name, match.path)}><code>{match.path}</code></Link>
            : <span><code>{match.path}</code> · {zh ? "路径重复" : "Ambiguous path"}</span>}
        </li>)}
      </ul> : <p>{waveform.availability === "AVAILABLE"
        ? (zh ? "波形索引里没有同时匹配层级和位宽的信号。" : "The waveform index has no signal matching this hierarchy and width.")
        : (waveform.reason ?? waveform.availability)}</p>}
      {matches.length > 1 ? <p>{zh ? "有多个匹配路径，请选择对应的仿真实例。" : "Multiple paths match. Choose the simulation instance."}</p> : null}
      <Link to={waveformHref(root, run.run_id, run.manifest_version, stage, ref.name)}>
        {zh ? "浏览归档波形" : "Browse archived waveform"}</Link>
    </> : null}
  </section>;
}

function waveformHref(root: string, run: string, manifest: number, stage: string, artifact: string, path?: string) {
  const params = new URLSearchParams({ manifest: String(manifest), mode: "index" });
  if (path) params.set("signal", path);
  return `${root}/runs/${run}/waveforms/${encodeURIComponent(stage)}/${encodeURIComponent(artifact)}?${params}`;
}

function NetlistCells({ value }: { value: GateNetlistSlice }) {
  const zh = useI18n().lang === "zh";
  if (value.status === "scope_missing") return <p>{zh ? "综合网表中未保留此实例层级。" : "The netlist does not preserve this instance hierarchy."}</p>;
  if (value.status === "target_missing") return <p>{zh ? "优化后的网表里没有保留这个实例或网络名。" : "This instance or net name was not preserved in synthesis."}</p>;
  return <>
    <p><code>{value.module}</code> · {value.rows.length}/{value.total} {zh ? "个单元" : "cells"}
      {value.flattened ? (zh ? " · 展平网表中的关联单元" : " · connected cells in flattened netlist") : ""}</p>
    {!value.rows.length ? <p>{zh ? "该范围没有驱动或接收单元。" : "No cells connected in this scope."}</p> : null}
    <ul className="revision-contract-list">
      {value.rows.map(cell => <li key={cell.name}><details>
        <summary><code>{cell.type}</code> · <code>{cell.name}</code></summary>
        {cell.pins.map(pin => <p key={pin.pin}><code>{pin.pin}</code> · {pin.direction} · {pin.width} bit
          <br /><code>{pin.lanes.map(bit => typeof bit === "number" ? `#${bit}` : `'${bit}'`).join(" ")}{pin.width > pin.lanes.length ? " …" : ""}</code></p>)}
        {cell.pin_count > cell.pins.length ? <p>{cell.pins.length}/{cell.pin_count} {zh ? "个引脚" : "pins"}</p> : null}
      </details></li>)}
    </ul>
  </>;
}
