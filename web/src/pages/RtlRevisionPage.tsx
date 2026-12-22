import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { IdeDesignClient } from "../api/ideDesigns";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useI18n } from "../i18n/I18nContext";
import {
  bitNumber, formatBitRanges, matchSource, moduleAt, own, traceSignal, type RtlIndex, type RtlIndexView,
  type RtlSourceSpan,
} from "../lib/rtlIndex";
import "./RtlRevisionPage.css";

type Props = { ide: IdeDesignClient; root: string; designId: string; revisionId: string; canManage: boolean };

export function RtlRevisionPage({ ide, root, designId, revisionId, canManage }: Props) {
  const zh = useI18n().lang === "zh";
  const base = root + "/designs/" + encodeURIComponent(designId);
  const [query] = useSearchParams();
  const action = useAction();
  const [built, setBuilt] = useState<RtlIndexView | null>(null);
  const loaded = useAbortableLoad(async signal => {
    const result = await ide.rtlIndex(designId, revisionId, signal);
    if (result.revision_id !== revisionId || (result.index && result.index.design_id !== designId)) {
      throw new Error("RTL index belongs to a different revision or design.");
    }
    return result;
  }, [ide, designId, revisionId]);
  const view = built ?? loaded.data;
  const index = view?.index;
  const sourcePath = query.get("source");
  const sourceLine = Number(query.get("line"));
  const reverse = sourcePath && Number.isSafeInteger(sourceLine) && sourceLine > 0
    ? { path: sourcePath, line: sourceLine, scope: query.getAll("rtlScope").slice(0, 64), instance: query.get("rtlInstance") }
    : null;
  return <DesignShell root={root} designId={designId} current="canvas" eyebrow="RTL" title={zh ? "RTL 结构索引" : "RTL structure index"}>
    <section className="rtl-index-workbench" aria-label={zh ? "RTL 结构索引" : "RTL structure index"}>
      <header className="rtl-index-toolbar">
        <Link className="button small" to={base + "/canvas"}>{zh ? "返回设计画布" : "Back to design canvas"}</Link>
        <strong>{zh ? "固定版本 RTL" : "Revision RTL"}</strong>
        <code title={revisionId}>{revisionId.slice(0, 10)}</code>
        {index ? <span className="muted" title={index.compiler}>
          {index.top} · {Object.keys(index.modules).length} {zh ? "个模块定义" : "module definitions"}
        </span> : null}
        {view?.artifact ? <span className="muted" title={view.artifact.checksum}>rtl-index.json · v{view.artifact.version}</span> : null}
      </header>
      <CapabilityNotice error={loaded.error ?? action.error} onRetry={loaded.refresh} capability="RTL structure index" />
      {loaded.loading && !view ? <p role="status">{zh ? "正在读取索引…" : "Loading index…"}</p> : null}
      {index ? <RevisionBrowser key={query.toString()} index={index} filesUrl={base + "/files"}
        canvasUrl={base + "/canvas"} reverse={reverse} /> : null}
      {view && !index ? <div className="rtl-index-empty">
        <h2>{view.status === "NOT_INDEXED" ? (zh ? "此版本尚未建立索引" : "This revision has no index") : view.status}</h2>
        { canManage && view.status !== "NOT_INSTALLED" ? <button type="button" className="button button-primary"
          disabled={action.busy} onClick={() => void action.perform(async () => {
            const result = await ide.buildRtlIndex(designId, revisionId);
            if (result.revision_id !== revisionId || (result.index && result.index.design_id !== designId)) {
              throw new Error("RTL index belongs to a different revision or design.");
            }
            return result;
          }, setBuilt)}>{action.busy ? (zh ? "正在展开 RTL…" : "Elaborating RTL…") : (zh ? "生成 RTL 索引" : "Build RTL index")}</button> : null}
      </div> : null}
    </section>
  </DesignShell>;
}

function RevisionBrowser({ index, filesUrl, canvasUrl, reverse }: {
  index: RtlIndex; filesUrl: string; canvasUrl: string;
  reverse: { path: string; line: number; scope: string[]; instance: string | null } | null;
}) {
  const zh = useI18n().lang === "zh";
  const [scope, setScope] = useState<string[]>([]);
  const [signal, setSignal] = useState<string | null>(null);
  const [instance, setInstance] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [lane, setLane] = useState<number | null>(null);
  const mod = moduleAt(index, scope);
  const wire = signal && mod ? own(mod.ports, signal) ?? own(mod.wires, signal) : undefined;
  const cell = instance && mod ? own(mod.instances, instance) : undefined;
  const trace = useMemo(() => wire ? traceSignal(index, scope, wire, lane) : null, [index, lane, scope, wire]);
  const reverseMatches = useMemo(() => {
    if (!reverse) return null;
    const result = matchSource(index, reverse.path, reverse.line);
    const inScope = (scope: string[]) => scope.length === reverse.scope.length && scope.every((step, i) => step === reverse.scope[i]);
    const priority = (match: (typeof result.matches)[number]) => inScope(match.scope)
      ? (reverse.instance && match.kind === "instance" && match.name === reverse.instance ? 2 : 1) : 0;
    return { ...result, matches: result.matches.sort((a, b) => priority(b) - priority(a)) };
  }, [index, reverse]);
  const canvasQuery = new URLSearchParams({ rtlRevision: index.revision_id });
  for (const step of scope) canvasQuery.append("rtlScope", step);
  if (signal !== null) canvasQuery.set("rtlSignal", signal);
  if (instance !== null) canvasQuery.set("rtlInstance", instance);

  function enter(path: string[], port: string | null = null, child: string | null = null) {
    setScope(path); setSignal(port); setInstance(child); setFilter(""); setLane(null);
  }
  function sourceLinks(spans: RtlSourceSpan[], label: string) {
    if (!spans.length) return <p className="muted">{zh ? "工具未提供此对象的源码位置" : "No source position was published for this object."}</p>;
    return <ul className="rtl-index-list">
      {spans.map((span, pos) => {
        const params = new URLSearchParams({ revision: index.revision_id, file: span.path,
          line: String(span.start_line), column: String(span.start_column),
          checksum: index.file_checksums[span.path] ?? "" });
        return <li key={pos}><Link to={filesUrl + "?" + params}>
          {label} <code>{span.path}:{span.start_line}:{span.start_column}</code>
        </Link></li>;
      })}
    </ul>;
  }
  if (!mod) return null;
  const condition = filter.trim().toLowerCase();
  const signals = [...Object.entries(mod.ports), ...Object.entries(mod.wires)].filter(([name]) => name.toLowerCase().includes(condition));
  const cells = Object.entries(mod.instances);
  const children = cells.filter(([, child]) => !!own(index.modules, child.type));
  const operations = cells.filter(([, child]) => !own(index.modules, child.type));
  const shownOps = operations.filter(([name, op]) => (name + " " + op.type).toLowerCase().includes(condition));
  return <>
    <nav className="rtl-index-trail" aria-label={zh ? "RTL 层级" : "RTL hierarchy"}>
      {[index.top, ...scope].map((name, depth) => <button className="button small" type="button" key={depth}
        aria-current={depth === scope.length ? "location" : undefined}
        onClick={() => enter(scope.slice(0, depth))}>{name}</button>)}
      <span className="muted">{mod.name}</span>
      <Link className="button small" to={`${canvasUrl}?${canvasQuery}`}>{zh ? "在画布中定位" : "Locate on canvas"}</Link>
    </nav>
    <div className="rtl-index-columns">
      <aside className="rtl-index-pane">
        <h2>{zh ? "子模块" : "Child instances"} <small>{children.length}</small></h2>
        <ul className="rtl-index-list">
          {children.map(([name, child]) => <li key={name}>
            <button type="button" className="rtl-index-row" title={name} onClick={() => enter([...scope, name])}>
              <code>{name}</code><small>{own(index.modules, child.type)?.name}</small>
            </button>
          </li>)}
        </ul>
        {sourceLinks(mod.source, zh ? "模块定义" : "Module definition")}
      </aside>
      <section className="rtl-index-pane" aria-label={zh ? "当前层信号" : "Scope signals"}>
        <div className="rtl-index-panel-title">
          <h2>{zh ? "端口和信号" : "Ports and nets"} <small>{signals.length}</small></h2>
          <input type="search" aria-label={zh ? "查找信号或 RTL 单元" : "Filter signals or RTL cells"} value={filter} onChange={e => setFilter(e.target.value)} />
        </div>
        <ul className="rtl-index-list">
          {signals.slice(0, 240).map(([name, net]) => <li key={name}>
            <button type="button" className="rtl-index-row" title={name} aria-pressed={name === signal}
              onClick={() => { setSignal(name); setLane(null); setInstance(null); }}>
              <code>{name}</code>
              <small>{"direction" in net ? String(net.direction) + " · " : ""}{net.bits.length} bit</small>
            </button>
          </li>)}
        </ul>
        {signals.length > 240 ? <p className="muted">{zh ? "显示前 240 项，可使用搜索缩小范围。" : "Showing 240 signals. Filter to narrow the list."}</p> : null}
        <details>
          <summary>{zh ? "RTL 单元" : "RTL cells"} · {shownOps.length}</summary>
          <ul className="rtl-index-list">
            {shownOps.slice(0, 120).map(([name, op]) => <li key={name}><button type="button" className="rtl-index-row"
              title={name} onClick={() => { setSignal(null); setInstance(name); }}>
              <code>{op.type}</code><small>{name}</small>
            </button></li>)}
          </ul>
        </details>
      </section>
      <aside className="rtl-index-pane" aria-label={zh ? "信号追踪" : "Signal trace"}>
        {reverse && reverseMatches ? <>
          <h2>{zh ? "源码对应对象" : "Source matches"}</h2>
          <p className="mono">{reverse.path}:{reverse.line}</p>
          <ul className="rtl-index-list">
            {reverseMatches.matches.map((match, pos) => <li key={pos}>
              <button type="button" className="rtl-index-row" onClick={() => enter(match.scope,
                match.kind === "signal" ? match.name : null, match.kind === "instance" ? match.name : null)}>
                <code>{[index.top, ...match.scope, match.kind === "module" ? null : match.name].filter(Boolean).join(" / ")}</code>
                <small>{match.kind}</small>
              </button>
            </li>)}
          </ul>
          {!reverseMatches.matches.length ? <p className="muted">{zh ? "这一行没有工具提供的定位信息" : "No tool location covers this line."}</p> : null}
          {reverseMatches.truncated ? <p className="muted">{zh ? "结果达到显示上限" : "Result limit reached."}</p> : null}
        </> : null}
        {cell && instance ? <>
          <h2>{instance}</h2>
          {sourceLinks(cell.source, zh ? "实例化位置" : "Instantiation")}
          {own(index.modules, cell.type) ? <button type="button" className="button small" onClick={() => enter([...scope, instance])}>
            {zh ? "进入实例" : "Enter instance"}
          </button> : null}
        </> : null}
        {wire && trace ? <>
          <h2>{signal}</h2>
          {sourceLinks(wire.source, zh ? "打开源码" : "Open source")}
          <label className="rtl-index-lane">{zh ? "追踪位" : "Trace bit"}
            <select value={lane ?? ""} onChange={e => setLane(e.target.value === "" ? null : Number(e.target.value))}>
              <option value="">{zh ? "整条总线" : "Entire signal"}</option>
              {wire.bits.map((_, position) => {
                const bit = bitNumber(wire, position);
                return <option key={bit} value={bit}>{bit}</option>;
              })}
            </select>
          </label>
          <h3>{zh ? "连接端点" : "Connected endpoints"} · {trace.hits.length}</h3>
          {trace.constants.length ? <p>{zh ? "常量" : "Constants"} {trace.constants.join(", ")}</p> : null}
          <ul className="rtl-index-list">
            {trace.hits.map(hit => <li key={JSON.stringify([hit.scope, hit.port])} className="rtl-index-hit">
              <button type="button" className="rtl-index-row" disabled={hit.terminal}
                title={[index.top, ...hit.scope, hit.port].join(" / ")} onClick={() => enter(hit.scope, hit.port)}>
                <code>{[index.top, ...hit.scope, hit.port].join(" / ")}</code>
                <small>{hit.direction} {formatBitRanges(hit.bits)}</small>
              </button>
              {hit.terminal && hit.source.length > 0 ? sourceLinks(hit.source, zh ? "打开源码" : "Open source") : null}
            </li>)}
          </ul>
          {trace.truncated ? <p className="muted">{zh ? "追踪达到显示上限，可选一位缩小范围。" : "Trace limit reached. Choose a bit to narrow the trace."}</p> : null}
        </> : null}
        {!reverse && !wire && !cell ? <p className="muted">{zh ? "选择一个端口或信号开始追踪。" : "Select a port or net to trace connectivity."}</p> : null}
      </aside>
    </div>
  </>;
}
