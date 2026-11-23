/**
 * RTL Canvas：可编辑框图。左模块库、中画布、右属性 + AI 建议。
 *
 * 结构权威是用户画的图（modules / ports / nets），保存在本机 localStorage，
 * 不上传、不执行、不从 run 反推。运行与验证状态在 Run viewer 里，这里只给跳转。
 */
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { useApi } from "../api/provider";
import type { DesignId } from "../api/types";
import { Panel } from "../components/Panel";
import { StatusBadge } from "../components/StatusBadge";
import { AdvicePanel } from "../components/rtl-designer/AdvicePanel";
import { DesignerCanvas, type PortRef } from "../components/rtl-designer/DesignerCanvas";
import { InspectorPanel } from "../components/rtl-designer/InspectorPanel";
import { LocalChecks } from "../components/rtl-designer/LocalChecks";
import { ModuleLibrary } from "../components/rtl-designer/ModuleLibrary";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useDesigns } from "../hooks/useDesigns";
import { triggerDownload } from "../lib/download";
import { errorMessage } from "../lib/errors";
import {
  addPort,
  connect,
  createModule,
  designStorageKey,
  draftForDesign,
  emptyDesign,
  exportDesign,
  findModule,
  findPort,
  lintDesign,
  loadDesign,
  MAX_MODULES,
  moveModule,
  patchModule,
  removeModule,
  removeNet,
  removePort,
  saveDesign,
  syncIdCursor,
  type DesignGraph,
  type ModuleKind,
} from "../lib/rtlDesign";

const DESIGN_IDS: readonly DesignId[] = ["fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"];

type DraftSource = "storage" | "template" | "empty";

function parseDesign(value: string | null): DesignId {
  return value !== null && (DESIGN_IDS as readonly string[]).includes(value)
    ? (value as DesignId)
    : "fifo";
}

function bootstrap(design: DesignId): { graph: DesignGraph; source: DraftSource } {
  try {
    const stored = loadDesign(window.localStorage, design);
    if (stored !== null) {
      syncIdCursor(stored);
      return { graph: stored, source: "storage" };
    }
  } catch {
    // localStorage 不可用（隐私模式）：退回模板，页面会显示未保存提示。
  }
  const draft = draftForDesign(design);
  syncIdCursor(draft);
  return { graph: draft, source: draft.modules.length > 0 ? "template" : "empty" };
}

function uniqueName(graph: DesignGraph, base: string): string {
  const used = new Set(graph.modules.map((module) => module.name.toLowerCase()));
  let candidate = base;
  let index = 1;
  while (used.has(candidate.toLowerCase())) {
    index += 1;
    candidate = `${base}_${index}`;
  }
  return candidate;
}

/** 新块落在画布下方的空带里；密集时允许重叠，用户可拖动。 */
function nextSlot(graph: DesignGraph): { x: number; y: number } {
  const count = graph.modules.length;
  return { x: 60 + (count % 4) * 240, y: 540 + ((count * 7) % 3) * 90 };
}

export function CanvasPage() {
  const { client } = useApi();
  const designs = useDesigns(client);
  const [params, setParams] = useSearchParams();
  const [boot] = useState(() => bootstrap(parseDesign(params.get("design"))));

  const [design, setDesign] = useState<DesignId>(boot.graph.design as DesignId);
  const [graph, setGraph] = useState<DesignGraph>(boot.graph);
  const [source, setSource] = useState<DraftSource>(boot.source);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedNetId, setSelectedNetId] = useState<string | null>(null);
  const [pending, setPending] = useState<PortRef | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [armed, setArmed] = useState<"clear" | "template" | null>(null);

  const issues = useMemo(() => lintDesign(graph), [graph]);
  const selected = selectedId === null ? null : findModule(graph, selectedId);
  const runs = useAbortableLoad((signal) => client.listRuns(20, signal), [client]);
  const designRuns = runs.data?.items.filter((run) => run.design === design) ?? [];

  useEffect(() => {
    try {
      saveDesign(window.localStorage, graph);
      setStorageError(null);
    } catch (cause) {
      setStorageError(cause instanceof Error ? cause.message : String(cause));
    }
  }, [graph]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPending(null);
        setNotice(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const changeDesign = (next: DesignId) => {
    const boot = bootstrap(next);
    setDesign(next);
    setGraph(boot.graph);
    setSource(boot.source);
    setSelectedId(null);
    setSelectedNetId(null);
    setPending(null);
    setNotice(null);
    setArmed(null);
    setParams((current) => {
      const copy = new URLSearchParams(current);
      copy.set("design", next);
      return copy;
    });
  };

  const addBlock = (kind: Exclude<ModuleKind, "io">) => {
    if (graph.modules.length >= MAX_MODULES) {
      setNotice(`A diagram holds at most ${MAX_MODULES} blocks.`);
      return;
    }
    const name = uniqueName(graph, kind);
    const module = createModule(kind, name, nextSlot(graph), {
      width: 8,
      depth: kind === "memory" || kind === "fifo" ? 16 : undefined,
    });
    setGraph({ ...graph, modules: [...graph.modules, module] });
    setSelectedId(module.id);
    setSelectedNetId(null);
  };

  const addPin = (direction: "input" | "output") => {
    if (graph.modules.length >= MAX_MODULES) {
      setNotice(`A diagram holds at most ${MAX_MODULES} blocks.`);
      return;
    }
    const name = uniqueName(graph, direction === "input" ? "in" : "out");
    const module = createModule("io", name, nextSlot(graph), { ioDirection: direction, width: 1 });
    setGraph({ ...graph, modules: [...graph.modules, module] });
    setSelectedId(module.id);
    setSelectedNetId(null);
  };

  const handlePortClick = (ref: PortRef) => {
    const module = findModule(graph, ref.module);
    const port = module === null ? null : findPort(module, ref.port);
    if (module === null || port === null) {
      return;
    }
    if (pending === null) {
      if (port.direction !== "output") {
        setNotice("Start a wire from an output port, then click an input port.");
        return;
      }
      setPending(ref);
      setNotice(null);
      return;
    }
    if (port.direction === "output") {
      setPending(ref);
      setNotice(null);
      return;
    }
    const result = connect(graph, pending, ref);
    if (result.error !== null) {
      setNotice(result.error);
      return;
    }
    setGraph(result.graph);
    setPending(null);
    setNotice(null);
  };

  const loadTemplate = () => {
    const draft = draftForDesign(design);
    syncIdCursor(draft);
    setGraph(draft);
    setSelectedId(null);
    setSelectedNetId(null);
    setPending(null);
    setArmed(null);
    setNotice(
      draft.modules.length === 0
        ? "No starter template is registered for this design."
        : "Fixed FIFO block template loaded. It is not model output and not parsed from a run.",
    );
  };

  const clearDiagram = () => {
    setGraph(emptyDesign(design));
    setSelectedId(null);
    setSelectedNetId(null);
    setPending(null);
    setArmed(null);
    setNotice("Diagram cleared in this browser. Previous drawing is not kept.");
  };

  const exportJson = () => {
    triggerDownload(
      new Blob([exportDesign(graph)], { type: "application/json" }),
      `rtl-canvas-${design}.json`,
    );
  };

  const designOptions = designs.data?.items.map((item) => item.design) ?? [...DESIGN_IDS];

  const banner =
    source === "template"
      ? "Started from the fixed FIFO block template: not model output and not parsed from a run. Edits stay in this browser."
      : source === "storage"
        ? `Loaded from this browser (${designStorageKey(design)}). Nothing is uploaded.`
        : "Empty diagram. Add blocks from the library, then wire output pins to input pins.";

  return (
    <Panel
      title="RTL Canvas"
      hint="Editable block diagram. The drawing is the structure of record for AI advice; it is not parsed from a run and never executes anything."
      actions={
        <>
          <label className="field designer-design-select">
            <span>Design</span>
            <select
              value={design}
              onChange={(event) => changeDesign(event.target.value as DesignId)}
            >
              {designOptions.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button" onClick={exportJson}>
            Export JSON
          </button>
        </>
      }
    >
      <p className={`notice designer-banner${storageError !== null ? " notice-warn" : ""}`}>
        {storageError !== null ? `This browser refused local storage: ${storageError}` : banner}
      </p>

      <div className="designer-layout">
        <aside className="designer-pane designer-pane-library" aria-label="Module library">
          <ModuleLibrary
            onAdd={addBlock}
            onAddPin={addPin}
            onLoadTemplate={() => {
              if (armed === "template") {
                loadTemplate();
                return;
              }
              setArmed("template");
              setNotice("Click “Load FIFO template” again to replace the current drawing.");
            }}
            onClear={() => {
              if (armed === "clear") {
                clearDiagram();
                return;
              }
              setArmed("clear");
              setNotice("Click “Clear diagram” again to remove all blocks and wires.");
            }}
            templateAvailable={draftForDesign(design).modules.length > 0}
          />
        </aside>

        <section className="designer-pane designer-pane-canvas" aria-label="Diagram">
          <DesignerCanvas
            graph={graph}
            selectedId={selectedId}
            selectedNetId={selectedNetId}
            pending={pending}
            onSelectModule={(id) => {
              setSelectedId(id);
              setSelectedNetId(null);
            }}
            onSelectNet={(id) => {
              setSelectedNetId(id);
              setSelectedId(null);
            }}
            onPortClick={handlePortClick}
            onMove={(id, x, y) => setGraph((current) => moveModule(current, id, x, y))}
          />
          {pending !== null ? (
            <div className="row designer-pending">
              <span className="muted">
                Wiring from{" "}
                <span className="mono">
                  {pending.module}.{pending.port}
                </span>
              </span>
              <button type="button" className="button small" onClick={() => setPending(null)}>
                Cancel wire
              </button>
            </div>
          ) : null}
          {notice !== null ? <p className="designer-notice">{notice}</p> : null}
          <LocalChecks issues={issues} onSelectModule={setSelectedId} />
          <p className="muted designer-note">
            Diagram: {graph.modules.length} blocks, {graph.nets.length} nets. Stored only in this
            browser; the server never receives the drawing.
          </p>
        </section>

        <aside className="designer-pane designer-pane-side" aria-label="Inspector and advice">
          <InspectorPanel
            graph={graph}
            selectedId={selectedId}
            selectedNetId={selectedNetId}
            onPatch={(id, patch) => setGraph((current) => patchModule(current, id, patch))}
            onRemoveModule={(id) => {
              setGraph((current) => removeModule(current, id));
              setSelectedId(null);
            }}
            onAddPort={(id, port) => setGraph((current) => addPort(current, id, port))}
            onRemovePort={(id, portId) => setGraph((current) => removePort(current, id, portId))}
            onRemoveNet={(id) => {
              setGraph((current) => removeNet(current, id));
              setSelectedNetId(null);
            }}
          />
          <AdvicePanel client={client} graph={graph} module={selected} />

          <div className="designer-inspector">
            <p className="designer-section-title">Validation status</p>
            <p className="muted designer-note">
              Run results live in the run viewer. This canvas is never executed.
            </p>
            {runs.error ? (
              <p className="inline-error">{errorMessage(runs.error)}</p>
            ) : runs.loading && runs.data === null ? (
              <p className="muted">Loading runs…</p>
            ) : designRuns.length === 0 ? (
              <p className="muted">No runs recorded for {design}.</p>
            ) : (
              <ul className="plain-list designer-runs">
                {designRuns.slice(0, 5).map((run) => (
                  <li key={run.run_id}>
                    <StatusBadge status={run.status} />{" "}
                    <Link className="link-button mono" to={`/runs/${encodeURIComponent(run.run_id)}?tab=canvas`}>
                      {run.run_id}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            <Link className="button small" to="/runs">
              Open runs
            </Link>
          </div>
        </aside>
      </div>
    </Panel>
  );
}
