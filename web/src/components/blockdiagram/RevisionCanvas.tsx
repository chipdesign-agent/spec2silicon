import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useI18n } from "../../i18n/I18nContext";
import { revisionGraph, type RevisionGraph } from "../../lib/blockdiagram/revisionGraph";
import { SELECT_TOOL } from "../../lib/blockdiagram/tools";
import type { CanvasIssue } from "../../lib/blockdiagram/types";
import { formatBitRanges, moduleAt, own, rtlPortLabel, traceSignal, type RtlIndex, type RtlModule, type RtlSourceSpan, type RtlWire } from "../../lib/rtlIndex";
import type { RtlEvidenceSignal } from "../../lib/rtlEvidence";
import { BlockCanvas } from "./BlockCanvas";
import { RtlEvidencePanel, type RtlEvidenceAccess } from "./RtlEvidencePanel";
import { PanelLeftIcon, PanelRightIcon } from "./icons";
import { useBlockEditor } from "./useBlockEditor";

const NO_DRAFT_DIAGNOSTICS: CanvasIssue[] = [];

interface Panels {
  explorerCollapsed: boolean;
  railCollapsed: boolean;
  toggleExplorer: () => void;
  toggleRail: () => void;
  evidenceAccess?: RtlEvidenceAccess;
}

export interface RevisionFocus {
  scope: string[];
  instance?: string;
  signal?: string;
}

export function RevisionCanvas({ index, includeCells, filesUrl, onEnterScope, focus, ...panels }: {
  index: RtlIndex;
  includeCells: boolean;
  filesUrl: string;
  onEnterScope: (depth: number) => void;
  focus?: RevisionFocus;
} & Panels) {
  const initialPath = focus?.scope ?? [];
  const [path, setPath] = useState<string[]>(() => moduleAt(index, initialPath) ? initialPath : []);
  const [initialFocus, setInitialFocus] = useState(focus);
  const zh = useI18n().lang === "zh";
  const module = moduleAt(index, path);
  const graph = useMemo(() => module ? revisionGraph(index, module, includeCells, initialFocus?.instance) : null,
    [index, module, includeCells, initialFocus?.instance]);
  if (!graph || !module) return <p role="alert">{zh ? "该版本的 RTL 层级无法读取。" : "The revision hierarchy could not be opened."}</p>;
  return <RevisionScope key={JSON.stringify([path, includeCells])} graph={graph} index={index}
    module={module} path={path} focus={initialFocus}
    setPath={(next) => { setInitialFocus(undefined); setPath(next); onEnterScope(next.length); }} filesUrl={filesUrl} {...panels} />;
}

function SourceLink({ source, index, filesUrl, scope, instance }: {
  source: RtlSourceSpan; index: RtlIndex; filesUrl: string; scope?: string[]; instance?: string;
}) {
  const zh = useI18n().lang === "zh";
  const checksum = index.file_checksums[source.path];
  if (!checksum) return null;
  const query = new URLSearchParams({ revision: index.revision_id, file: source.path, checksum,
    line: String(source.start_line), column: String(source.start_column) });
  for (const step of scope ?? []) query.append("rtlScope", step);
  if (instance) query.set("rtlInstance", instance);
  const location = `${source.path}:${source.start_line}:${source.start_column}`;
  return <Link to={`${filesUrl}?${query}`} aria-label={`${zh ? "打开 RTL 源码" : "Open RTL source"} ${location}`}>
    <code>{location}</code></Link>;
}

function SignalDetails({ index, module, path, wire, filesUrl, navigate }: {
  index: RtlIndex; module: RtlModule; path: string[]; wire: RtlWire; filesUrl: string;
  navigate: (scope: string[]) => void;
}) {
  const zh = useI18n().lang === "zh";
  const [expanded, setExpanded] = useState(false);
  const aliases = useMemo(() => {
    const bits = new Set(wire.bits.filter((bit): bit is number => typeof bit === "number"));
    if (!bits.size) return [];
    return [...Object.entries(module.ports), ...Object.entries(module.wires)].filter(([, candidate]) => {
      const present = new Set(candidate.bits.filter(bit => typeof bit === "number" && bits.has(bit)));
      return present.size === bits.size;
    }).slice(0, 6);
  }, [module, wire]);
  const trace = useMemo(() => expanded ? traceSignal(index, path, wire, null) : null, [expanded, index, path, wire]);
  return <>
    {aliases.length > 0 ? <section>
      <h4>{zh ? "覆盖这些连接位的信号" : "Signals carrying these lanes"}</h4>
      <ul className="revision-contract-list">
        {aliases.map(([name, alias]) => <li key={name}><code>{rtlPortLabel(name, alias)}</code>
          {alias.source[0] ? <SourceLink source={alias.source[0]} index={index} filesUrl={filesUrl} scope={path} /> : null}</li>)}
      </ul>
    </section> : null}
    <button type="button" className="button small" aria-expanded={expanded}
      onClick={() => setExpanded(open => !open)}>{zh ? "跨层追踪" : "Trace across hierarchy"}</button>
    {trace ? <section aria-label={zh ? "追踪端点" : "Trace endpoints"}>
      {trace.constants.length ? <p>{zh ? "常量" : "Constants"} · {trace.constants.join(", ")}</p> : null}
      <ul className="revision-contract-list">
        {trace.hits.map(hit => <li key={JSON.stringify([hit.scope, hit.port])}>
          <code>{[index.top, ...hit.scope, hit.port].join(" / ")}</code>
          <small>{hit.direction} {formatBitRanges(hit.bits)}</small>
          <div className="row wrap">
            {hit.scope.length && !hit.terminal ? <button className="button small" type="button" onClick={() => navigate(hit.scope)}>
              {zh ? "进入层级" : "Open scope"}</button> : null}
            {hit.source[0] ? <SourceLink source={hit.source[0]} index={index} filesUrl={filesUrl} scope={hit.scope} /> : null}
          </div>
        </li>)}
      </ul>
      {!trace.hits.length && !trace.constants.length ? <p className="muted">{zh ? "索引中没有可追踪端点。" : "No endpoints in the index."}</p> : null}
      {trace.truncated ? <p role="status">{zh ? "已达到追踪上限。" : "Trace limit reached."}</p> : null}
    </section> : null}
  </>;
}

function RevisionScope({ graph, index, module, path, setPath, focus, filesUrl, explorerCollapsed, railCollapsed, toggleExplorer, toggleRail, evidenceAccess }: {
  graph: RevisionGraph;
  index: RtlIndex;
  module: RtlModule;
  path: string[];
  focus?: RevisionFocus;
  setPath: (path: string[]) => void;
  filesUrl: string;
} & Panels) {
  const zh = useI18n().lang === "zh";
  const editor = useBlockEditor("fifo", { hosted: { initialDoc: graph.doc } });
  const [focusedSignal, setFocusedSignal] = useState(focus?.signal);
  const focusedWire = focusedSignal ? own(module.ports, focusedSignal) ?? own(module.wires, focusedSignal) : undefined;
  const initialSelection = useMemo(() => {
    if (focus?.instance) {
      const block = [...graph.nodes].find(([, node]) => node.instance === focus.instance)?.[0];
      return block ? { blocks: [block], net: null } : null;
    }
    const wire = focus?.signal && (own(module.ports, focus.signal) ?? own(module.wires, focus.signal));
    if (!wire) return null;
    const bits = new Set(wire.bits);
    const net = Object.values(graph.doc.nets).find(candidate => candidate.rtl?.bits.every(bit => bits.has(bit)));
    return net ? { blocks: [], net: net.id } : null;
  }, [focus, graph, module]);
  const { setSelection } = editor;
  useEffect(() => {
    if (initialSelection) setSelection(initialSelection);
  }, [initialSelection, setSelection]);
  const selectedBlock = editor.selectedBlocks[0];
  const selected = selectedBlock && graph.nodes.get(selectedBlock.id);
  const selectedNet = editor.selectedNet;
  const connection = selectedNet && graph.connections.get(selectedNet.id);
  const [portId, setPortId] = useState<string | null>(null);
  const [connectionsOpen, setConnectionsOpen] = useState(false);
  const [evidenceMode, setEvidenceMode] = useState<"netlist" | "waveform" | null>(null);
  const selectedPort = selectedBlock && graph.ports.get(selectedBlock.id)?.find(port => `${port.block}/${port.port}` === portId);
  const source = selected?.source[0] ?? (selected ? undefined : module.source[0]);
  const netWire = useMemo<RtlWire | null>(() => selectedNet?.rtl
    ? { bits: selectedNet.rtl.bits, offset: 0, upto: false, source: [] } : null, [selectedNet]);
  const signal = focusedWire ?? netWire ?? selectedPort?.pin;
  let waveTarget: RtlEvidenceSignal | undefined;
  if (focusedWire && focusedSignal) {
    waveTarget = { scope: path, name: focusedSignal, width: focusedWire.bits.length };
  } else {
    const endpoints = selectedPort ? [selectedPort] : connection ? [connection.driver, connection.load] : [];
    for (const endpoint of endpoints) {
      const instance = graph.nodes.get(endpoint.block)?.instance;
      const scope = instance ? [...path, instance] : path;
      const child = moduleAt(index, scope);
      const declared = child && own(child.ports, endpoint.name);
      if (!declared) continue;
      waveTarget = { scope, name: endpoint.name, width: declared.bits.length };
      break;
    }
  }
  const netlistScope = waveTarget?.scope ?? (selected?.canEnter && selected.instance ? [...path, selected.instance] : path);
  const netInScope = waveTarget?.name;
  const instanceInScope = !netInScope && netlistScope === path ? selected?.instance : undefined;

  function enter(id: string): boolean {
    const node = graph.nodes.get(id);
    if (!node?.canEnter || !node.instance) return false;
    setPath([...path, node.instance]);
    return true;
  }

  function endpoint({ block, name }: { block: string; name: string }): string {
    const entry = graph.doc.blocks[block];
    return `${graph.nodes.get(block)?.instance ?? entry?.name}.${name}`;
  }

  return <>
    <aside className={`blocks-rail blocks-rail-left${explorerCollapsed ? " blocks-rail-collapsed" : ""}`}
      aria-label={zh ? "版本 RTL 层级" : "Revision RTL hierarchy"}>
      <div className="blocks-rail-title-row">
        {!explorerCollapsed ? <strong>{zh ? "RTL 层级" : "RTL hierarchy"}</strong> : null}
        <button type="button" className="ws-panel-toggle" aria-expanded={!explorerCollapsed}
          aria-label={zh ? "切换 RTL 层级" : "Toggle RTL hierarchy"} onClick={toggleExplorer}><PanelLeftIcon size={14} /></button>
      </div>
      {!explorerCollapsed ? <div className="blocks-rail-content">
        <nav className="blocks-breadcrumb" aria-label={zh ? "当前 RTL 层级" : "Current RTL scope"}>
          {[index.top, ...path].map((name, depth) => <button className="button small" type="button" key={depth}
            aria-current={depth === path.length ? "location" : undefined} title={name}
            onClick={() => setPath(path.slice(0, depth))}>{name}</button>)}
        </nav>
        <p className="muted">{editor.blocks.length} {zh ? "个块" : "blocks"} · {editor.nets.length} {zh ? "条连线" : "connections"}</p>
        <ul className="rtl-index-list">
          {[...graph.nodes].filter(([, node]) => node.canEnter).map(([id, node]) => <li key={id}>
            <button type="button" className="rtl-index-row" title={node.instance} onClick={() => enter(id)}>
              <code>{node.instance}</code><small>{node.type}</small>
            </button>
          </li>)}
        </ul>
        {graph.hiddenInstances > 0 ? <p className="muted">{zh
          ? `${graph.hiddenInstances} 个内部单元可切换到 RTL 查看。`
          : `Switch to RTL to see ${graph.hiddenInstances} internal cells.`}</p> : null}
        {graph.truncated ? <p role="status">{zh ? "当前层级达到绘制上限。完整列表见 RTL 结构索引。" : "This scope reached the drawing limit. Open the RTL index for the full list."}</p> : null}
        {graph.connections.size ? <details onToggle={event => setConnectionsOpen(event.currentTarget.open)}>
          <summary>{zh ? "本层连线" : "Scope connections"}</summary>
          {connectionsOpen ? <select className="revision-connection-picker" aria-label={zh ? "选择 RTL 连线" : "Select RTL connection"}
            value={selectedNet?.id ?? ""} onChange={event => {
              const id = event.target.value;
              setFocusedSignal(undefined);
              setPortId(null);
              setSelection({ blocks: [], net: id || null });
              if (id) { editor.centerOnNet(id); if (railCollapsed) toggleRail(); }
            }}>
            <option value="">{zh ? "选择连线" : "Choose connection"}</option>
            {[...graph.connections].map(([id, item]) => <option key={id} value={id}>
              {endpoint(item.driver)} → {endpoint(item.load)} · {graph.doc.nets[id]?.rtl?.width} bit
            </option>)}
          </select> : null}
        </details> : null}
      </div> : null}
    </aside>
    <div className="blocks-stage workspace-draft-diagram">
      <BlockCanvas editor={{ ...editor, issues: NO_DRAFT_DIAGNOSTICS }} tool={SELECT_TOOL} onToolChange={() => undefined}
        onSelectPort={(block, port) => { setFocusedSignal(undefined); setPortId(`${block}/${port}`); if (railCollapsed) toggleRail(); }}
        onSelectSignal={() => { setFocusedSignal(undefined); setPortId(null); if (railCollapsed) toggleRail(); }}
        onOpenBlock={enter} readOnly keyboardScope="canvas" />
    </div>
    <aside className={`blocks-rail blocks-rail-right${railCollapsed ? " blocks-rail-collapsed" : ""}`}
      aria-label={zh ? "RTL 属性" : "RTL properties"}>
      <div className="blocks-rail-title-row">
        {!railCollapsed ? <strong>{zh ? "RTL 属性" : "RTL properties"}</strong> : null}
        <button type="button" className="ws-panel-toggle" aria-expanded={!railCollapsed}
          aria-label={zh ? "切换 RTL 属性" : "Toggle RTL properties"} onClick={toggleRail}><PanelRightIcon size={14} /></button>
      </div>
      {!railCollapsed ? <div className="blocks-rail-content revision-contract">
        <button className="button small" type="button" onClick={() => editor.fitToContent()}>
          {zh ? "适配视图" : "Fit view"}
        </button>
        {connection ? <>
          <h4>{selectedNet?.rtl?.width} bit</h4>
          <dl className="revision-endpoints">
            <dt>{zh ? "驱动端" : "Driver"}</dt><dd><code>{endpoint(connection.driver)}{formatBitRanges(connection.lanes.map(lane => lane.from))}</code></dd>
            <dt>{zh ? "接收端" : "Load"}</dt><dd><code>{endpoint(connection.load)}{formatBitRanges(connection.lanes.map(lane => lane.to))}</code></dd>
          </dl>
          {connection.lanes.length > 1 ? <details>
            <summary>{zh ? "逐位映射" : "Bit mapping"}</summary>
            <code>{connection.lanes.slice(0, 128).map(lane => `${lane.from} → ${lane.to}`).join(" · ")}</code>
            {connection.lanes.length > 128 ? <p className="muted">{zh ? "仅显示前 128 位。" : "Showing the first 128 lanes."}</p> : null}
          </details> : null}
        </> : <>
          <h4><code>{selected?.instance ?? selectedBlock?.name ?? focusedSignal ?? module.name}</code></h4>
          {selected?.instance ? <p className="muted">{selected.type}</p> : null}
          {source ? <SourceLink source={source} index={index} filesUrl={filesUrl} scope={path} instance={selected?.instance} /> : null}
          {selectedBlock && selected?.canEnter ? <button className="button small" type="button" onClick={() => enter(selectedBlock.id)}>
            {zh ? "进入实例" : "Enter instance"}
          </button> : null}
          {selectedBlock ? <ul className="revision-contract-list">
            {graph.ports.get(selectedBlock.id)?.map(port => <li key={port.port}>
              <button type="button" className="rtl-index-row" aria-pressed={selectedPort === port}
                onClick={() => { setFocusedSignal(undefined); setPortId(`${port.block}/${port.port}`); }}>
                <code>{rtlPortLabel(port.name, port.declaration)}</code><small>{port.pin.direction} · {port.pin.bits.length} bit</small>
              </button>
              {selectedPort === port && port.declaration.source[0] ? <SourceLink source={port.declaration.source[0]}
                index={index} filesUrl={filesUrl} scope={selected?.instance ? [...path, selected.instance] : path} /> : null}
            </li>)}
          </ul> : null}
        </>}
        {signal ? <SignalDetails key={selectedNet?.id ?? portId} index={index} module={module} path={path}
          wire={signal} filesUrl={filesUrl} navigate={setPath} /> : null}
        {evidenceAccess ? <>
          <div className="row wrap">
            <button type="button" className="button small" aria-expanded={evidenceMode === "netlist"}
              onClick={() => setEvidenceMode(mode => mode === "netlist" ? null : "netlist")}>
              {zh ? "局部门级网表" : "Local gate netlist"}</button>
            {waveTarget ? <button type="button" className="button small" aria-expanded={evidenceMode === "waveform"}
              onClick={() => setEvidenceMode(mode => mode === "waveform" ? null : "waveform")}>
              {zh ? "波形信号" : "Waveform signal"}</button> : null}
          </div>
          {evidenceMode && (evidenceMode === "netlist" || waveTarget) ? <RtlEvidencePanel
            key={JSON.stringify([evidenceMode, netlistScope, instanceInScope, netInScope, waveTarget])}
            access={evidenceAccess} mode={evidenceMode} index={index} path={netlistScope}
            instance={instanceInScope} net={netInScope} target={waveTarget} /> : null}
        </> : null}
      </div> : null}
    </aside>
  </>;
}
