import { useState, type ReactNode } from "react";

import { revealReply } from "../AssistantDrawer";
import { ApiError } from "../../api/shared";
import type { DiagramSketch, WorkspaceClient } from "../../api/workspace";
import { parseDoc } from "../../lib/blockdiagram/doc";
import type { CanvasBlock, CanvasDoc, CanvasNet } from "../../lib/blockdiagram/types";

const MIN_REQUIREMENT = 8;
const MAX_REQUIREMENT = 4000;

function sketchDocument(
  sketch: DiagramSketch,
  reservedBlockIds: readonly string[],
  canvasDesign: string,
  currentBlocks: readonly CanvasBlock[],
  currentNets: readonly CanvasNet[],
): CanvasDoc {
  const blocks: Record<string, CanvasBlock> = {};
  const nets: Record<string, CanvasNet> = {};
  const blockOrder: string[] = [];
  const netOrder: string[] = [];
  const inputPins = sketch.blocks.filter((block) => block.kind === "io" && block.io_direction === "input");
  const outputPins = sketch.blocks.filter((block) => block.kind === "io" && block.io_direction === "output");
  const internal = sketch.blocks.filter((block) => block.kind !== "io");
  const pinRow = (id: string, pins: typeof inputPins): number => pins.findIndex((pin) => pin.id === id);
  let largestId = reservedBlockIds.reduce((largest, id) => {
    const match = /^m([1-9][0-9]*)$/.exec(id);
    return match ? Math.max(largest, Number(match[1])) : largest;
  }, 0);
  const currentByName = new Map(currentBlocks.map((block) => [block.name.toLocaleLowerCase(), block]));
  const matched = new Map(sketch.blocks.map((block) => {
    const previous = currentByName.get(block.name.toLocaleLowerCase());
    return [block.id, previous?.kind === block.kind ? previous : undefined] as const;
  }));
  const remap = new Map<string, string>();
  for (const block of sketch.blocks) {
    const previous = matched.get(block.id);
    if (previous) remap.set(block.id, previous.id);
    else remap.set(block.id, `m${++largestId}`);
  }
  const portRemap = new Map<string, string>();
  const endpointKey = (block: string, port: string) => `${block}\u0000${port}`;
  for (const block of sketch.blocks) {
    const previous = matched.get(block.id);
    for (const port of block.ports) {
      const oldPort = previous?.ports.find((item) => item.name.toLocaleLowerCase() === port.name.toLocaleLowerCase());
      portRemap.set(endpointKey(block.id, port.id), oldPort?.id ?? port.id);
    }
  }
  const netKey = (fromBlock: string, fromPort: string, toBlock: string, toPort: string) =>
    `${fromBlock}\u0000${fromPort}\u0000${toBlock}\u0000${toPort}`;
  const oldNets = new Map(currentNets.map((net) => [netKey(net.from.block, net.from.port, net.to.block, net.to.port), net]));
  let largestNetId = currentNets.reduce((largest, net) => {
    const match = /^n([1-9][0-9]*)$/.exec(net.id);
    return match ? Math.max(largest, Number(match[1])) : largest;
  }, 0);

  for (const block of sketch.blocks) {
    let x: number;
    let y: number;
    if (block.kind === "io" && block.io_direction === "input") {
      x = 40;
      y = 100 + pinRow(block.id, inputPins) * 180;
    } else if (block.kind === "io") {
      x = 1120;
      y = 100 + pinRow(block.id, outputPins) * 180;
    } else {
      const index = internal.findIndex((item) => item.id === block.id);
      x = 340 + (index % 3) * 260;
      y = 100 + Math.floor(index / 3) * 200;
    }
    const id = remap.get(block.id)!;
    const previous = matched.get(block.id);
    blocks[id] = {
      id,
      parent_id: previous?.parent_id ?? null,
      name: block.name,
      kind: block.kind,
      x: previous?.x ?? x,
      y: previous?.y ?? y,
      width: block.width,
      ...(block.depth == null ? {} : { depth: block.depth }),
      ...(block.io_direction == null ? {} : { io_direction: block.io_direction }),
      ...(previous?.note == null ? {} : { note: previous.note }),
      ...(previous?.gate == null ? {} : { gate: previous.gate }),
      ports: block.ports.map((port) => ({ ...port, id: portRemap.get(endpointKey(block.id, port.id)) ?? port.id })),
      collapsed: previous?.collapsed ?? false,
    };
    blockOrder.push(id);
  }
  sketch.nets.forEach((net) => {
    const fromBlock = remap.get(net.from_module)!;
    const fromPort = portRemap.get(endpointKey(net.from_module, net.from_port)) ?? net.from_port;
    const toBlock = remap.get(net.to_module)!;
    const toPort = portRemap.get(endpointKey(net.to_module, net.to_port)) ?? net.to_port;
    const previous = oldNets.get(netKey(fromBlock, fromPort, toBlock, toPort));
    const id = previous?.id ?? `n${++largestNetId}`;
    nets[id] = {
      id,
      scope_id: null,
      from: { block: fromBlock, port: fromPort },
      to: { block: toBlock, port: toPort },
    };
    netOrder.push(id);
  });

  const document = parseDoc({
    schema: 2,
    design: canvasDesign,
    blocks,
    nets,
    block_order: blockOrder,
    net_order: netOrder,
    cursor: { block: largestId, net: largestNetId },
  });
  if (!document) throw new Error("The proposed graph did not pass the canvas document parser.");
  return document;
}

interface SketchDelta {
  addedBlocks: string[];
  removedBlocks: string[];
  changedBlocks: Array<{ name: string; changes: string[] }>;
  addedNets: string[];
  removedNets: string[];
}

function compareSketch(
  blocks: readonly CanvasBlock[],
  nets: readonly CanvasNet[],
  sketch: DiagramSketch,
): SketchDelta {
  const key = (name: string, kind: string) => `${name.toLocaleLowerCase()}\u0000${kind}`;
  const current = new Map(blocks.map((block) => [key(block.name, block.kind), block]));
  const proposed = new Map(sketch.blocks.map((block) => [key(block.name, block.kind), block]));
  const addedBlocks: string[] = [];
  const removedBlocks: string[] = [];
  const changedBlocks: SketchDelta["changedBlocks"] = [];

  for (const block of sketch.blocks) {
    const previous = current.get(key(block.name, block.kind));
    if (!previous) {
      addedBlocks.push(`${block.name} (${block.kind})`);
      continue;
    }
    const changes: string[] = [];
    if (previous.width !== block.width) changes.push(`width ${previous.width} → ${block.width}`);
    if ((previous.depth ?? null) !== (block.depth ?? null)) changes.push(`depth ${previous.depth ?? "unset"} → ${block.depth ?? "unset"}`);
    if ((previous.io_direction ?? null) !== (block.io_direction ?? null)) {
      changes.push(`direction ${previous.io_direction ?? "unset"} → ${block.io_direction ?? "unset"}`);
    }
    const oldPorts = new Map(previous.ports.map((port) => [port.name.toLocaleLowerCase(), port]));
    const newPorts = new Map(block.ports.map((port) => [port.name.toLocaleLowerCase(), port]));
    for (const port of block.ports) {
      const oldPort = oldPorts.get(port.name.toLocaleLowerCase());
      if (!oldPort) changes.push(`add port ${port.name} (${port.direction}, ${port.width}b)`);
      else if (oldPort.direction !== port.direction || oldPort.width !== port.width) {
        changes.push(`port ${port.name}: ${oldPort.direction} ${oldPort.width}b → ${port.direction} ${port.width}b`);
      }
    }
    for (const port of previous.ports) {
      if (!newPorts.has(port.name.toLocaleLowerCase())) changes.push(`remove port ${port.name}`);
    }
    if (changes.length) changedBlocks.push({ name: block.name, changes });
  }
  for (const block of blocks) {
    if (!proposed.has(key(block.name, block.kind))) removedBlocks.push(`${block.name} (${block.kind})`);
  }

  const currentById = new Map(blocks.map((block) => [block.id, block]));
  const describeCurrentNet = (net: CanvasNet): string => {
    const from = currentById.get(net.from.block);
    const to = currentById.get(net.to.block);
    const fromPort = from?.ports.find((port) => port.id === net.from.port);
    const toPort = to?.ports.find((port) => port.id === net.to.port);
    return `${from?.name ?? net.from.block}.${fromPort?.name ?? net.from.port} → ${to?.name ?? net.to.block}.${toPort?.name ?? net.to.port}`;
  };
  const currentNetLabels = new Map(nets.map((net) => [describeCurrentNet(net), net]));
  const proposedBlocks = new Map(sketch.blocks.map((block) => [block.id, block]));
  const describeProposedNet = (net: DiagramSketch["nets"][number]): string => {
    const from = proposedBlocks.get(net.from_module);
    const to = proposedBlocks.get(net.to_module);
    const fromPort = from?.ports.find((port) => port.id === net.from_port);
    const toPort = to?.ports.find((port) => port.id === net.to_port);
    return `${from?.name ?? net.from_module}.${fromPort?.name ?? net.from_port} → ${to?.name ?? net.to_module}.${toPort?.name ?? net.to_port}`;
  };
  const proposedNetLabels = new Set(sketch.nets.map(describeProposedNet));
  const currentLabels = [...currentNetLabels.keys()];
  const proposedLabels = [...proposedNetLabels];
  return {
    addedBlocks,
    removedBlocks,
    changedBlocks,
    addedNets: proposedLabels.filter((label) => !currentNetLabels.has(label)),
    removedNets: currentLabels.filter((label) => !proposedNetLabels.has(label)),
  };
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 503) return "AI diagram generation is unavailable because no model is configured.";
    return `${error.code || "REQUEST_FAILED"} (${error.status}): ${error.message}`;
  }
  return error instanceof Error ? error.message : "Diagram generation failed.";
}

export function GenerateDiagramPanel({
  api,
  designId,
  canvasDesignKey,
  existingBlockIds,
  currentBlocks,
  currentNets,
  applyBlockedReason,
  disabled,
  onApply,
  composer,
  focusName,
}: {
  api: WorkspaceClient;
  designId: string;
  canvasDesignKey?: string;
  existingBlockIds: readonly string[];
  currentBlocks: readonly CanvasBlock[];
  currentNets: readonly CanvasNet[];
  applyBlockedReason?: string;
  disabled: boolean;
  onApply: (document: CanvasDoc) => void;
  composer: {
    text: string;
    transcript: ReactNode;
    render: (busy: boolean, enabled: boolean, generate: () => void) => ReactNode;
  };
  focusName?: string;
}): JSX.Element {
  const requirement = composer.text;
  const [candidate, setCandidate] = useState<DiagramSketch | null>(null);
  const [candidateBasis, setCandidateBasis] = useState<string | null>(null);
  const [candidateOrigin, setCandidateOrigin] = useState<{ blocks: CanvasBlock[]; nets: CanvasNet[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);
  const focus = focusName ? `\n\nSelection: ${focusName}` : "";
  const prompt = requirement.trim() + focus;
  const canGenerate = !disabled && !busy && requirement.trim().length >= MIN_REQUIREMENT && prompt.length <= MAX_REQUIREMENT;
  const current_diagram = {
    blocks: currentBlocks.map((block) => ({
      id: block.id,
      name: block.name,
      kind: block.kind,
      width: block.width,
      ...(block.depth === undefined ? {} : { depth: block.depth }),
      ...(block.io_direction === undefined ? {} : { io_direction: block.io_direction }),
      ...(block.note === undefined ? {} : { note: block.note }),
      ...(block.gate === undefined ? {} : { gate: block.gate }),
      ports: block.ports.map((port) => ({ ...port })),
    })),
    nets: currentNets.map((net) => ({
      from_module: net.from.block,
      from_port: net.from.port,
      to_module: net.to.block,
      to_port: net.to.port,
    })),
  };
  const basis = JSON.stringify({ requirement: prompt, current_diagram });
  const candidateIsStale = candidate !== null && candidateBasis !== basis;
  const delta = candidate && candidateOrigin
    ? compareSketch(candidateOrigin.blocks, candidateOrigin.nets, candidate)
    : null;

  async function generate(): Promise<void> {
    const requestedBasis = basis;
    const requestedOrigin = { blocks: [...currentBlocks], nets: [...currentNets] };
    setBusy(true);
    setError("");
    setCandidate(null);
    setCandidateBasis(null);
    setCandidateOrigin(null);
    setReplaceConfirmed(false);
    try {
      const sketch = await api.sketchDiagram(designId, prompt, current_diagram);
      setCandidate(sketch);
      setCandidateBasis(requestedBasis);
      setCandidateOrigin(requestedOrigin);
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
    <div className="assistant-scroll">
    {composer.transcript}
    <section className="stack ai-diagram-generator" aria-label="Diagram changes">
      {error ? <p ref={revealReply} role="alert" className="inline-error">{error}</p> : null}
      {candidate ? (
        <section ref={revealReply} className="ai-diagram-candidate" aria-label="Generated diagram candidate">
          <h3>Candidate review</h3>
          <p>{candidate.summary}</p>
          {delta ? <div className="ai-diagram-delta" aria-label="Changes from current diagram">
            <h4>Proposed changes</h4>
            {!delta.addedBlocks.length && !delta.removedBlocks.length && !delta.changedBlocks.length && !delta.addedNets.length && !delta.removedNets.length
              ? <p className="muted">No structural changes detected.</p>
              : <>
                {delta.addedBlocks.length ? <p><strong>Added blocks</strong>: {delta.addedBlocks.join(", ")}</p> : null}
                {delta.removedBlocks.length ? <p><strong>Removed blocks</strong>: {delta.removedBlocks.join(", ")}</p> : null}
                {delta.changedBlocks.length ? <div><strong>Changed blocks</strong><ul>{delta.changedBlocks.map((block) => <li key={block.name}><strong>{block.name}</strong>: {block.changes.join("; ")}</li>)}</ul></div> : null}
                {delta.addedNets.length ? <div><strong>Added connections</strong><ul>{delta.addedNets.map((net) => <li key={net}>{net}</li>)}</ul></div> : null}
                {delta.removedNets.length ? <div><strong>Removed connections</strong><ul>{delta.removedNets.map((net) => <li key={net}>{net}</li>)}</ul></div> : null}
              </>}
          </div> : null}
          <p className="muted mono">{candidate.blocks.length} blocks · {candidate.nets.length} nets · {candidate.provenance}</p>
          {candidate.assumptions.length ? <>
            <h4>Assumptions to review</h4>
            <ul>{candidate.assumptions.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul>
          </> : null}
          <p className="muted">Specification source: {candidate.spec_source}{candidate.spec_digest ? ` · ${candidate.spec_digest}` : ""}</p>
          <p className="muted">{candidate.disclaimer}</p>
          {candidateIsStale ? <p role="status" className="notice notice-warn">The requirement or canvas changed after this candidate was generated. Generate a fresh candidate before applying it.</p> : null}
          {applyBlockedReason ? <p role="status" className="notice notice-warn">{applyBlockedReason}</p> : null}
          {existingBlockIds.length > 0 ? <label className="ai-diagram-replace-confirm">
            <input type="checkbox" checked={replaceConfirmed} onChange={(event) => setReplaceConfirmed(event.target.checked)} />
            Apply this complete candidate to the current {existingBlockIds.length}-block diagram
          </label> : null}
          <button
            type="button"
            className="button button-primary"
            disabled={disabled || candidateIsStale || !!applyBlockedReason || (existingBlockIds.length > 0 && !replaceConfirmed)}
            onClick={() => {
              try {
                onApply(sketchDocument(candidate, existingBlockIds, canvasDesignKey ?? candidate.design_key, currentBlocks, currentNets));
              } catch (cause) {
                setError(errorText(cause));
              }
            }}
          >
            Apply candidate to canvas
          </button>
        </section>
      ) : null}
    </section>
    </div>
    <div className="copilot-footer">
      {composer.render(busy, canGenerate, () => { if (canGenerate) void generate(); })}
    </div>
    </>
  );
}
