import { describe, expect, it } from "vitest";

import { bitNumber, matchSource, traceSignal, type RtlIndex, type RtlPort, type RtlSourceSpan } from "./rtlIndex";
import { signalBranches } from "./blockdiagram/architecture";
import { revisionGraph } from "./blockdiagram/revisionGraph";
import { buildSceneIndex } from "./blockdiagram/spatial";

const at = (line: number): RtlSourceSpan => ({
  path: "rtl/top.sv", start_line: line, end_line: line, start_column: 4, end_column: 7,
});
const port = (bits: RtlPort["bits"], line: number, upto = false, offset = 0): RtlPort => ({
  bits, direction: "input", source: [at(line)], upto, offset,
});

const index: RtlIndex = {
  schema_version: 1, recipe: "test", design_id: "test", revision_id: "test", snapshot_hash: "test",
  top: "top", compiler: "test", native_checksum: "test", file_checksums: {},
  modules: {
    top: {
      name: "top", blackbox: false, source: [], wires: {},
      ports: { a: port([10, 11, 12, 13], 4), other: port([30, 31], 5) },
      instances: {
        left: { type: "child", source: [at(6)], pins: { din: port([13, 11], 6) } },
        right: { type: "child", source: [at(7)], pins: { din: port([31, 30], 7) } },
        tied: { type: "child", source: [at(8)], pins: { din: port(["0", "0"], 8) } },
      },
    },
    child: {
      name: "child", blackbox: false, source: [], wires: {},
      ports: { din: port([10, 12], 14, true, 4) },
      instances: {
        later: { type: "leaf", source: [at(16)], pins: { x: port([10], 16) } },
      },
    },
    leaf: { name: "leaf", blackbox: false, source: [], wires: {}, ports: { x: port([18], 20) }, instances: {} },
  },
};

describe("elaborated connectivity", () => {
  it("renders a shared slice with its real width, declared range and per-pin mapping", () => {
    const graph = revisionGraph(index, index.modules.top!, false);
    const edge = Object.values(graph.doc.nets).find(net => net.rtl?.label === "a[3, 1]")!;
    expect(edge.rtl).toEqual({ label: "a[3, 1]", width: 2, bits: [13, 11] });
    expect(graph.doc.blocks[edge.to.block]?.ports[0]?.rtl).toEqual({ label: "din[4:5]", direction: "input" });
    expect(graph.connections.get(edge.id)?.lanes).toEqual([
      { bit: 13, from: 3, to: 5 }, { bit: 11, from: 1, to: 4 },
    ]);
    expect(Object.values(graph.doc.nets)).toHaveLength(2);
  });

  it("highlights fanout that shares the selected lanes and excludes other slices of the same port", () => {
    const top = index.modules.top!;
    const graph = revisionGraph(index, { ...top, instances: {
      ...top.instances,
      overlap: { type: "child", source: [], pins: { din: port([13, 12], 6) } },
      disjoint: { type: "child", source: [], pins: { din: port([10, 12], 6) } },
    } }, false);
    const edge = Object.values(graph.doc.nets).find(net => net.rtl?.label === "a[3, 1]")!;
    const branches = signalBranches(graph.doc, buildSceneIndex(graph.doc, null), edge);
    expect(branches.map(branch => graph.nodes.get(branch.to.block)?.instance).sort()).toEqual(["left", "overlap"]);
  });

  it("follows slices and concatenations in vector position without conflating repeated instances", () => {
    const bus = index.modules.top!.ports.a!;
    const trace = traceSignal(index, [], bus, 3);
    expect(trace.hits.map(hit => [hit.scope, hit.port, hit.bits])).toEqual([
      [[], "a", [3]],
      [["left"], "din", [5]],
      [["left", "later"], "x", [0]],
    ]);
    const childBus = index.modules.child!.ports.din!;
    expect(bitNumber(childBus, 0)).toBe(5);
    expect(traceSignal(index, ["left"], childBus, 4).hits.map(hit => [hit.scope, hit.port, hit.bits])).toEqual([
      [["left"], "din", [4]],
      [[], "a", [1]],
    ]);
    expect(traceSignal(index, ["tied"], childBus, 5).hits.map(hit => hit.scope)).toEqual([
      ["tied"], ["tied", "later"],
    ]);
  });

  it("offers all instances of the exact source declaration and matches instance statements", () => {
    expect(matchSource(index, "rtl/top.sv", 14).matches.map(hit => hit.scope)).toEqual([["left"], ["right"], ["tied"]]);
    expect(matchSource(index, "rtl/top.sv", 7).matches.map(hit => [hit.scope, hit.name])).toEqual([[[], "right"]]);
    expect(matchSource(index, "rtl/missing.sv", 14).matches).toEqual([]);
  });
});
