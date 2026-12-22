/** Agent 与 Classic 共存，缩放/关闭只改变布局，不取消服务端会话。 */
import { useEffect, useRef, useState } from "react";
import type { OrfsRunView } from "../../api/orfs";
import type { RegionContext } from "../../api/physicalRisk";
import type { WorkspaceClient } from "../../api/workspace";
import { OrfsExperimentPanel } from "../orfs/OrfsExperimentPanel";
import { PhysicalOptimizationPanel } from "./PhysicalOptimizationPanel";

export function PhysicalOptimizationWorkspace({ api, designId, selected, region, canManage, onClose, onOpenRun }: {
  api: WorkspaceClient; designId: string; selected: OrfsRunView | null; region: RegionContext | null;
  canManage: boolean; onClose: () => void; onOpenRun: (run: OrfsRunView) => void;
}) {
  const [mode, setMode] = useState<"agent" | "classic">("agent");
  const [expanded, setExpanded] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; width: number } | null>(null);
  useEffect(() => {
    const opener = document.activeElement;
    const node = host.current;
    (node?.querySelector<HTMLTextAreaElement>('textarea:not([disabled])') ?? node?.querySelector<HTMLButtonElement>('button'))?.focus();
    return () => { if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); };
  }, []);
  function size(width: number) { host.current?.parentElement?.style.setProperty("--optimization-width", `${Math.max(320, Math.min(1000, width))}px`); }
  return <div ref={host} className="physical-optimization-workspace" onKeyDown={event => {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onClose(); }
  }}>
    <div role="separator" aria-label="Resize optimization workspace" aria-orientation="vertical" tabIndex={0} className="physical-optimization-resizer"
      onKeyDown={event => { if (["ArrowLeft", "ArrowRight"].includes(event.key)) { event.preventDefault(); size((host.current?.getBoundingClientRect().width ?? 480) + (event.key === "ArrowLeft" ? 32 : -32)); } }}
      onPointerDown={event => { drag.current = { x: event.clientX, width: host.current?.getBoundingClientRect().width ?? 480 }; event.currentTarget.setPointerCapture(event.pointerId); }}
      onPointerMove={event => { if (drag.current) size(drag.current.width + drag.current.x - event.clientX); }}
      onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }} />
    <header><button className="button" aria-pressed={mode === "agent"} onClick={() => setMode("agent")}>Agent</button>
      <button className="button" aria-pressed={mode === "classic"} onClick={() => setMode("classic")}>Classic experiments</button>
      <button className="button" onClick={() => { size(expanded ? 480 : 860); setExpanded(!expanded); }}>{expanded ? "Dock" : "Expand review"}</button>
      <button className="button" aria-label="Close optimization workspace" onClick={onClose}>×</button></header>
    {mode === "agent" ? <PhysicalOptimizationPanel api={api} designId={designId} selected={selected} canManage={canManage} region={region} onOpenRun={onOpenRun} /> :
      <OrfsExperimentPanel api={api} designId={designId} selected={selected} canManage={canManage} onClose={onClose} onOpenRun={onOpenRun} />}
  </div>;
}
