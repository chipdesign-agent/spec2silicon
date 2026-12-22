import { listBlocks } from "./doc";
import { gateFor } from "./render/symbols";
import type { SceneIndex } from "./spatial";
import type { CanvasDoc, CanvasNet } from "./types";

export function architectureScope(doc: CanvasDoc, scopeId: string | null) {
  const parents = new Set(Object.values(doc.blocks).map(block => block.parent_id));
  const hiddenBlocks = new Set(listBlocks(doc, scopeId)
    .filter((block) => gateFor(block) !== null && !parents.has(block.id))
    .map((block) => block.id));
  if (hiddenBlocks.size === 0) return null;

  const blocks = { ...doc.blocks };
  for (const id of hiddenBlocks) delete blocks[id];
  const nets = { ...doc.nets };
  const hiddenNets = new Set<string>();
  for (const net of Object.values(doc.nets)) {
    if (hiddenBlocks.has(net.from.block) || hiddenBlocks.has(net.to.block)) {
      delete nets[net.id];
      hiddenNets.add(net.id);
    }
  }
  return {
    doc: {
      ...doc, blocks, nets,
      block_order: doc.block_order.filter(id => !hiddenBlocks.has(id)),
      net_order: doc.net_order.filter(id => !hiddenNets.has(id)),
    },
    hiddenBlocks: hiddenBlocks.size,
    hiddenNets: hiddenNets.size,
  };
}

/** Fanout is keyed by the exact driver port within the selected scope. */
export function signalBranches(doc: CanvasDoc, index: SceneIndex, selected: CanvasNet): CanvasNet[] {
  const adjacent = index.adjacency.get(selected.from.block);
  if (!adjacent) return [selected];
  const bits = selected.rtl ? new Set(selected.rtl.bits) : null;
  return Array.from(adjacent, id => doc.nets[id]).filter((net): net is CanvasNet =>
    net !== undefined && net.scope_id === selected.scope_id
      && net.from.block === selected.from.block && net.from.port === selected.from.port
      && (bits === null || !!net.rtl?.bits.some(bit => bits.has(bit))),
  );
}
